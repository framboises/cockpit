/* =========================================================================
   Detection -- poste de controle des intrusions (page /detection, detection.py)

   - Carte : canaux "detection d'intrusion" places, zones dessinees ; une
     camera ou une zone en cours d'intrusion clignote en rouge.
   - Journal (a droite, repliable) : un jour ou une nuit a la fois (fleches,
     bande des 14 jours), filtres replies, detections masquees annoncees ; la
     fiche d'une intrusion y prend la place de la liste.
   - Fiche : photos avec la cible encadree (cadre fourni par la camera),
     chronologie, traitement (vue, cloturee, note).
   - Configurer : trois onglets (groupes et horaires, cameras, zones). Pendant
     le trace d'une zone, le volet s'efface et la carte ne capte que le trace.
   ========================================================================= */
(function () {
    "use strict";

    var API = {
        config: "/api/detection/config",
        overview: "/api/detection/overview",
        days: "/api/detection/days",
        episodes: "/api/detection/episodes",
        status: "/api/detection/episodes/status",
        zones: "/api/detection/zones",
        groups: "/api/detection/groups",
        channels: "/api/detection/channels/",
        cameras: "/api/detection/cameras/",
    };
    var DAYS = [[1, "L"], [2, "M"], [3, "M"], [4, "J"], [5, "V"], [6, "S"], [7, "D"]];
    var POLL_MS = 10000;
    var TZ = "Europe/Paris";
    var CENTER = [47.938561, 0.224318];
    var TYPE = {
        human: { label: "Pieton", icon: "directions_walk", color: "#f97316", cls: "dt-b-human" },
        vehicle: { label: "Vehicule", icon: "directions_car", color: "#3b82f6", cls: "dt-b-vehicle" },
        other: { label: "Autre", icon: "help", color: "#94a3b8", cls: "dt-b-other" },
    };
    // Cadre de la cible signalee par la camera : TOUJOURS orange, quel que
    // soit le type (les questions d'avis parlent du "cadre orange" ; il etait
    // bleu pour un vehicule)
    var CIBLE_COLOR = "#f97316";
    var STATUS = { "new": "Nouvelle", seen: "Vue", closed: "Cloturee" };
    // Etiquette du cadre de la cible sur la photo
    var BOX_LABEL = { human: "personne", vehicle: "vehicule" };
    var PERIOD_LABEL = { "24h": "les dernieres 24 h", "7d": "les 7 derniers jours" };
    var NIGHT_END_H = 8, STRIP_DAYS = 14;

    // status "open" = defaut : cloturees masquees (annoncees dans "Masquees")
    // mode : day | night | 24h | 7d ; date "" = jour (ou nuit) en cours, suivi en direct
    var S = {
        mode: "day", date: "", type: "", zone: "", camera: "", status: "open", ai: "", planning: "", groupBy: "", grp: "",
        config: { channels: [], zones: [], groups: [] }, overview: null, items: [], next: null, seq: 0,
        openId: null, edit: false, placing: null, drawing: null, editZone: null, pollN: 0, ovSeq: 0, daysSeq: 0,
        days: [], stripEnd: "", cfgTab: "groups", cfgQ: "", cfgNoPos: false, cfgOpen: null, dragging: false,
    };
    var map, layers = { cams: null, zones: null, draw: null }, camMarkers = {}, zonePolys = {};

    /* ---------------- utilitaires ---------------- */
    function $(id) { return document.getElementById(id); }
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = text;
        return e;
    }
    function icon(n) { return el("span", "material-symbols-outlined", n); }
    function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ""; }
    function getJSON(url) {
        return fetch(url, { credentials: "same-origin" }).then(function (r) {
            if (!r.ok) throw new Error("HTTP " + r.status);
            return r.json();
        });
    }
    function send(method, url, body) {
        return fetch(url, {
            method: method, credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
            body: body ? JSON.stringify(body) : undefined,
        }).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (j) {
                if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
                return j;
            });
        });
    }
    function toast(t, m) { if (typeof showToast === "function") showToast(t, m); }
    function fmtTime(iso) { return iso ? new Date(iso).toLocaleTimeString("fr-FR", { timeZone: TZ, hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "--"; }
    function fmtHM(iso) { return iso ? new Date(iso).toLocaleTimeString("fr-FR", { timeZone: TZ, hour: "2-digit", minute: "2-digit" }) : "--"; }
    function fmtDay(iso) { return iso ? new Date(iso).toLocaleDateString("fr-FR", { timeZone: TZ, weekday: "short", day: "2-digit", month: "2-digit" }) : ""; }
    function dayKey(iso) { return iso ? new Date(iso).toLocaleDateString("fr-CA", { timeZone: TZ }) : ""; }
    function isToday(iso) { return dayKey(iso) === dayKey(new Date().toISOString()); }
    function fmtDur(s) {
        if (s < 60) return s + " s";
        if (s < 3600) return Math.floor(s / 60) + " min " + (s % 60 < 10 ? "0" : "") + (s % 60);
        return Math.floor(s / 3600) + " h " + Math.round((s % 3600) / 60) + " min";
    }
    function ago(iso) {
        var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
        if (s < 60) return "il y a " + Math.round(s) + " s";
        if (s < 3600) return "il y a " + Math.round(s / 60) + " min";
        if (s < 86400) return "il y a " + Math.round(s / 3600) + " h";
        return "le " + fmtDay(iso);
    }
    function kind(types) { return types.indexOf("human") >= 0 ? "human" : types.indexOf("vehicle") >= 0 ? "vehicle" : "other"; }
    function badge(cls, ic, text) {
        var b = el("span", "dt-badge " + cls);
        if (ic) b.appendChild(icon(ic));
        b.appendChild(document.createTextNode(text));
        return b;
    }
    function chanKey(ep) { return ep.camera_id + ":" + ep.channel; }
    function chanByKey(k) { return S.config.channels.filter(function (c) { return c.key === k; })[0]; }
    // Une IP = un lieu : les canaux d'un meme appareil (multi-capteurs)
    // partagent la position et un seul pin sur la carte.
    function devices() {
        var out = [], idx = {};
        S.config.channels.forEach(function (ch) {
            var d = idx[ch.camera_id];
            if (!d) {
                d = idx[ch.camera_id] = { id: ch.camera_id, name: ch.camera_name, path: ch.camera_path, channels: [],
                    map: ch.map, map_source: ch.map_source, geo_name: ch.geo_name };
                out.push(d);
            }
            d.channels.push(ch);
        });
        out.forEach(function (d) { d.key = d.channels.length > 1 ? d.id + ":*" : d.channels[0].key; });
        return out;
    }
    function devById(id) { return devices().filter(function (d) { return d.id === id; })[0]; }
    function zonesOfDevice(dv) {
        return (S.config.zones || []).filter(function (z) {
            return (z.links || []).some(function (l) { return l.camera_id === dv.id; });
        });
    }
    /* ---------------- jour / nuit du journal ---------------- */
    function addDays(key, n) { var d = new Date(key + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
    function dayText(key, opts) { return new Date(key + "T12:00:00Z").toLocaleDateString("fr-FR", Object.assign({ timeZone: "UTC" }, opts)); }
    // Jour en cours ; en mode Nuit, avant midi c'est encore la nuit de la veille
    function refDate() {
        var now = new Date(), today = now.toLocaleDateString("fr-CA", { timeZone: TZ });
        var h = +now.toLocaleTimeString("fr-FR", { timeZone: TZ, hour: "2-digit", hour12: false }).slice(0, 2);
        return S.mode === "night" && h < 12 ? addDays(today, -1) : today;
    }
    function selDate() { return S.date || refDate(); }
    function isDaily() { return S.mode === "day" || S.mode === "night"; }
    function isPast() { return isDaily() && !!S.date; }
    function periodText() {
        if (!isDaily()) return PERIOD_LABEL[S.mode];
        var k = selDate();
        if (S.mode === "night") {
            var d1 = { day: "numeric", month: "short" };
            return "Nuit du " + dayText(k, d1) + " au " + dayText(addDays(k, 1), d1);
        }
        return (S.date ? "" : "Aujourd'hui, ") + dayText(k, { weekday: "long", day: "numeric", month: "long" });
    }
    function setDay(key) {
        S.date = !key || key >= refDate() ? "" : key;
        $("dt-list").scrollTop = 0;
        if (!$("dt-detail").hidden) closeDetail(true);
        renderNav();
        refreshAll();
    }
    function setMode(m, keepDate) {
        S.mode = m;
        if (!isDaily() || !keepDate) S.date = "";
        if (S.date && S.date >= refDate()) S.date = "";
        renderNav();
    }
    function stepDay(n) {
        if (!isDaily()) setMode("day");
        if (n > 0 && !S.date) return;
        setDay(addDays(selDate(), n));
    }
    function renderNav() {
        $("dt-day-label").textContent = periodText();
        $("dt-date").max = refDate(); $("dt-date").value = isDaily() ? selDate() : "";
        $("dt-next").disabled = !isPast();
        $("dt-today").hidden = !isPast();
        $("dt-today").textContent = S.mode === "night" ? "Derniere nuit" : "Aujourd'hui";
        ["prev", "next"].forEach(function (k) {
            $("dt-" + k).title = (S.mode === "night" ? "Nuit " : "Jour ") + (k === "prev" ? "precedent" : "suivant") + (S.mode === "night" ? "e" : "") +
                " (fleche " + (k === "prev" ? "gauche" : "droite") + ")";
        });
        Array.prototype.forEach.call(document.querySelectorAll("#dt-period button"), function (b) { b.classList.toggle("active", b.dataset.period === S.mode); });
        renderStrip();
    }
    // Bande des 14 jours : hauteur = intrusions de la liste, point gris =
    // detections hors planning masquees ; clic = ce jour (ou cette nuit)
    function stripEnd() {
        var ref = refDate(), sel = selDate(), end = S.stripEnd || ref;
        if (end > ref) end = ref;
        if (sel > end || sel <= addDays(end, -STRIP_DAYS)) end = addDays(sel, 6) > ref ? ref : addDays(sel, 6);
        S.stripEnd = end === ref ? "" : end;
        return end;
    }
    function loadDays() {
        var seq = ++S.daysSeq, p = filterParams();
        p.delete("period"); p.delete("date");
        p.set("end", stripEnd()); p.set("n", STRIP_DAYS);
        if (S.mode === "night") p.set("mode", "night");
        return getJSON(API.days + "?" + p.toString()).then(function (d) {
            if (seq !== S.daysSeq) return;
            S.days = d.days; renderStrip();
        }).catch(function () { if (seq === S.daysSeq) { S.days = []; renderStrip(); } });
    }
    function renderStrip() {
        var box = $("dt-daystrip"), max = 1, sel = selDate();
        box.textContent = "";
        S.days.forEach(function (d) { max = Math.max(max, d.n); });
        S.days.forEach(function (d) {
            var b = el("button", "dt-day" + (isDaily() && d.date === sel ? " is-on" : "") + (d.n ? "" : " is-empty")); b.type = "button";
            var txt = dayText(d.date, { weekday: "long", day: "numeric", month: "long" }) + " : " + d.n + " intrusion" + (d.n > 1 ? "s" : "") +
                (d.hors ? ", " + d.hors + " hors planning masquee" + (d.hors > 1 ? "s" : "") : "");
            b.title = (S.mode === "night" ? "Nuit du " : "") + txt; b.setAttribute("aria-label", b.title);
            b.appendChild(el("b", "", d.n ? String(d.n) : ""));
            var bar = el("i"); bar.style.height = (d.n ? Math.max(3, Math.round(16 * d.n / max)) : 2) + "px"; b.appendChild(bar);
            b.appendChild(el("span", "", dayText(d.date, { weekday: "narrow" }) + " " + (+d.date.slice(8))));
            b.addEventListener("click", function () { if (!isDaily()) setMode("day"); setDay(d.date); });
            box.appendChild(b);
        });
    }

    /* ---------------- couleurs des groupes ---------------- */
    // Deux groupes de meme couleur seraient indiscernables sur la carte : le
    // second prend la couleur libre suivante (a l'affichage seulement)
    var PALETTE = ["#2563eb", "#16a34a", "#db2777", "#ca8a04", "#7c3aed", "#0891b2", "#ea580c", "#4d7c0f", "#9333ea", "#0f766e"];
    var gColors = {};
    function computeColors() {
        var used = {};
        gColors = {};
        S.config.groups.forEach(function (g) {
            var c = (g.color || PALETTE[0]).toLowerCase();
            if (used[c]) c = PALETTE.filter(function (x) { return !used[x] && !S.config.groups.some(function (o) { return (o.color || "").toLowerCase() === x; }); })[0] || c;
            used[c] = 1; gColors[g._id] = c;
        });
    }
    function gColor(g) { return gColors[g._id] || g.color; }
    function groupsOfDevice(dv) {
        return S.config.groups.filter(function (g) { return dv.channels.some(function (ch) { return (ch.groups || []).indexOf(g._id) >= 0; }); });
    }
    // Trace, placement ou zone en cours d'edition : cameras et zones ne
    // captent plus les clics, tout va a la carte
    function mapBusy() { return !!(S.drawing || S.placing || S.editZone); }

    function svgEl(tag, attrs) {
        var e = document.createElementNS("http://www.w3.org/2000/svg", tag);
        Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
        return e;
    }

    /* ---------------- carte ---------------- */
    function initMap() {
        // Zoom en bas a droite : le volet de configuration (a gauche) et la
        // fiche (a droite, en haut) ne le recouvrent jamais
        map = L.map("dt-map", { center: CENTER, zoom: 15, maxZoom: 22, zoomSnap: 0.5, zoomControl: false });
        // La carte est creee avant la mise en page definitive (bandeau des
        // groupes, compteurs) : sans re-mesure, une bande grise restait a
        // droite jusqu'au premier deplacement. On re-mesure a chaque
        // changement de taille du conteneur.
        if (window.ResizeObserver) {
            new ResizeObserver(function () { map.invalidateSize(); }).observe($("dt-map"));
        }
        setTimeout(function () { map.invalidateSize(); }, 300);
        var ign = L.tileLayer("https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/jpeg&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}", { attribution: "IGN-F/Geoplateforme", maxNativeZoom: 19, maxZoom: 22 });
        var osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "OSM", maxNativeZoom: 19, maxZoom: 22 });
        var aco = L.tileLayer("/tiles/{z}/{x}/{y}.png", { attribution: "ACO", tms: true, maxZoom: 22 });
        ign.addTo(map);
        window.CarteControles.poser(map, { fonds: [{ nom: "Plan", titre: "OpenStreetMap", couche: osm }, { nom: "ACO", titre: "Vue aerienne ACO", couche: aco }, { nom: "IGN", titre: "Vue aerienne IGN", couche: ign }] });
        layers.zones = L.layerGroup().addTo(map);
        layers.cams = L.layerGroup().addTo(map);
        layers.draw = L.layerGroup().addTo(map);
        map.on("click", onMapClick);
        map.on("mousemove", function (e) { if (S.drawing && S.drawing.points.length) { S.drawing.cursor = e.latlng; renderGuide(); } });
        map.on("dblclick", function () { if (S.drawing && S.drawing.points.length >= 3) finishDrawing(); });
    }

    function drawZones() {
        layers.zones.clearLayers();
        zonePolys = {};
        var stats = (S.overview && S.overview.by_zone) || {};
        S.config.zones.forEach(function (z) {
            if (!z.polygon || z.polygon.length < 3) return;
            // Zone en cours de modification : son contour editable est dans layers.draw
            var ed = S.editZone || (S.drawing && S.drawing.zone);
            if (ed && ed._id === z._id) return;
            var st = stats[z._id] || { n: 0, active: false };
            var poly = L.polygon(z.polygon, {
                color: st.active ? "#dc2626" : z.color, weight: st.active ? 4 : 2,
                fillColor: z.color, fillOpacity: st.active ? 0.35 : (S.zone === z._id ? 0.3 : 0.15),
                interactive: !mapBusy(),
            });
            // Infobulle en noeud texte : Leaflet interprete une chaine comme du HTML
            poly.bindTooltip(el("span", "", z.name + " - " + st.n + " intrusion" + (st.n > 1 ? "s" : "") + (st.active ? " (en cours)" : "")), { className: "dt-tip", sticky: true });
            poly.on("click", function (e) {
                L.DomEvent.stopPropagation(e);
                if (S.edit) { if (S.cfgTab === "zones") openZoneForm(z); return; }
                S.zone = S.zone === z._id ? "" : z._id;
                $("dt-zone").value = S.zone;
                updateFilterCount();
                refreshAll();
                if (isPhone()) setView("list");
            });
            poly.addTo(layers.zones);
            zonePolys[z._id] = poly;
        });
    }

    // Contour = couleur du groupe, pointilles = hors horaires ; FOND rouge =
    // en cours (un groupe peut etre rouge, le contour ne suffirait pas)
    function camIcon(dv, armed, st) {
        var gs = groupsOfDevice(dv), inGrp = !S.grp || gs.some(function (g) { return g._id === S.grp; });
        var wrap = el("div", "dt-cam-wrap" + (inGrp ? "" : " is-dim"));
        var m = el("div", "dt-cam-marker" + (st && st.active ? " is-active" : "") + (armed ? "" : " is-off") + (S.camera === dv.key || S.openCam === dv.id ? " is-sel" : ""));
        if (!(st && st.active)) m.style.borderColor = gs.length ? gColor(gs.filter(function (g) { return g._id === S.grp; })[0] || gs[0]) : "#94a3b8";
        m.appendChild(icon("videocam"));
        wrap.appendChild(m);
        if (st && st.new) wrap.appendChild(el("span", "dt-cam-badge", String(st.new)));
        return L.divIcon({ html: wrap, className: "", iconSize: [34, 34], iconAnchor: [17, 17] });
    }

    function drawCams() {
        if (S.dragging) return;  // ne pas retirer une camera qu'on est en train de glisser
        layers.cams.clearLayers();
        camMarkers = {};
        var stats = (S.overview && S.overview.by_channel) || {};
        devices().forEach(function (dv) {
            if (!dv.map) return;
            // Statistiques et etat cumules sur les canaux de l'appareil
            var st = null, armedAll = true, armedAny = false;
            dv.channels.forEach(function (ch) {
                var s = stats[ch.key];
                if (s) {
                    st = st || { n: 0, new: 0, active: false };
                    st.n += s.n; st.new += s.new; st.active = st.active || s.active;
                }
                if (ch.armed === false) armedAll = false; else armedAny = true;
            });
            var canDrag = S.edit && S.cfgTab === "cams" && !mapBusy();
            var gs = groupsOfDevice(dv);
            var mk = L.marker([dv.map.lat, dv.map.lng], { icon: camIcon(dv, armedAny, st), draggable: canDrag, interactive: !mapBusy(), zIndexOffset: 500 });
            var tip = el("span");
            tip.appendChild(el("b", "", dv.name + (dv.channels.length > 1 ? " (" + dv.channels.length + " canaux)" : "")));
            (gs.length ? gs : [null]).forEach(function (g) {
                tip.appendChild(el("div", "", g ? "Groupe " + g.name + " : " + g.state_label : "Sans groupe : active 24 h/24"));
            });
            if (st) tip.appendChild(el("div", "", st.n + " intrusion" + (st.n > 1 ? "s" : "") + " sur la periode"));
            if (armedAny && !armedAll) tip.appendChild(el("div", "", "Certains canaux sont hors horaires"));
            mk.bindTooltip(tip, { className: "dt-tip", direction: "top", offset: [0, -16] });
            mk.on("click", function () {
                if (S.edit) return;
                S.camera = S.camera === dv.key ? "" : dv.key;
                $("dt-camera").value = S.camera;
                updateFilterCount();
                refreshAll();
                if (isPhone()) setView("list");
            });
            mk.on("dragstart", function () { S.dragging = true; });
            mk.on("dragend", function () {
                var p = mk.getLatLng(), m = Math.round(map.distance(p, [dv.map.lat, dv.map.lng]));
                // La position est partagee avec toutes les cartes de Cockpit : un
                // glisser involontaire ne doit rien enregistrer
                showConfirmToast("Deplacer " + dv.name + " de " + m + " m ?", { okLabel: "Deplacer", type: "warning" }).then(function (ok) {
                    S.dragging = false;
                    if (ok) savePosition(dv, p.lat, p.lng); else drawCams();
                });
            });
            mk.addTo(layers.cams);
            dv.channels.forEach(function (ch) { camMarkers[ch.key] = mk; });
        });
    }

    // Legende de la carte = les groupes : couleur, etat, horaires ; clic =
    // n'afficher que ses cameras et ses intrusions
    function renderLegend() {
        var box = $("dt-map-legend"), devs = devices();
        box.textContent = "";
        function row(color, name, sub, on, cb) {
            var r = el("div", "dt-lg-row" + (on ? " is-on" : ""));
            var b = el(cb ? "button" : "span", "dt-lg-main"); if (cb) { b.type = "button"; b.setAttribute("aria-pressed", on ? "true" : "false"); b.addEventListener("click", cb); }
            var i = el("i"); i.style.borderColor = color; b.appendChild(i);
            var t = el("span", "dt-lg-txt"); t.appendChild(el("b", "", name)); if (sub) t.appendChild(el("small", "", sub));
            b.appendChild(t); r.appendChild(b); box.appendChild(r);
            return r;
        }
        S.config.groups.forEach(function (g) {
            var mine = devs.filter(function (d) { return groupsOfDevice(d).indexOf(g) >= 0; });
            var miss = mine.filter(function (d) { return !d.map; }).length;
            var r = row(gColor(g), g.name, g.state_label + " - " + mine.length + " camera" + (mine.length > 1 ? "s" : "") + (miss ? ", dont " + miss + " non placee" + (miss > 1 ? "s" : "") : ""),
                S.grp === g._id, function () {
                    S.grp = S.grp === g._id ? "" : g._id; $("dt-group").value = S.grp;
                    updateFilterCount(); refreshAll(); renderLegend();
                    var pts = mine.filter(function (d) { return d.map; }).map(function (d) { return [d.map.lat, d.map.lng]; });
                    if (S.grp && pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.3), { maxZoom: 18 }); else if (!S.grp) fitAll();
                });
            if (!g.armed) r.classList.add("is-off");
            var h = el("button", "dt-icon-btn"); h.type = "button"; h.title = "Horaires de " + g.name; h.setAttribute("aria-label", h.title);
            h.appendChild(icon("schedule")); h.addEventListener("click", function () { openGroupForm(g); });
            r.appendChild(h);
        });
        if (devs.some(function (d) { return d.map && !groupsOfDevice(d).length; })) row("#94a3b8", "Sans groupe", "24 h/24");
        box.appendChild(el("div", "dt-lg-note", "Trait plein : active. Pointilles : hors horaires. Fond rouge : intrusion en cours."));
    }

    // Carte cachee (page ouverte en mode Trafic / Galerie / Carte globale) :
    // taille nulle, un cadrage donnerait la Terre entiere. On le refait des
    // que la carte redevient visible (IADetection.refresh).
    var needFit = false;
    function fitAll() {
        if (!$("dt-map").offsetWidth) { needFit = true; return; }
        needFit = false;
        var pts = [];
        S.config.channels.forEach(function (c) { if (c.map) pts.push([c.map.lat, c.map.lng]); });
        S.config.zones.forEach(function (z) { (z.polygon || []).forEach(function (p) { pts.push(p); }); });
        if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.06), { maxZoom: 19 });
    }

    /* ---------------- donnees ---------------- */
    function filterParams() {
        var p = new URLSearchParams();
        // Jour en cours : "today" (fin ouverte) ; jour passe ou nuit : avec date
        p.set("period", S.mode === "day" && !S.date ? "today" : S.mode);
        if (S.mode === "night" || isPast()) p.set("date", selDate());
        if (S.type) p.set("type", S.type);
        if (S.zone) p.set("zone", S.zone);
        if (S.grp) p.set("group", S.grp);
        if (S.camera) p.set("camera", S.camera);
        if (S.status) p.set("status", S.status);
        if (S.ai) p.set("ai", S.ai);
        if (S.planning) p.set("planning", S.planning);
        return p;
    }

    function loadConfig() {
        return getJSON(API.config).then(function (c) {
            S.config = c;
            S.config.groups = c.groups || [];
            computeColors();
            fillSelects();
            renderArmPanel();
            renderLegend();
            updateFilterCount();
            drawZones();
            drawCams();
            // Pas pendant une saisie (recherche) : le champ perdrait le curseur
            if (S.edit && !S.editZone && !S.drawing && !$("dt-config-body").contains(document.activeElement)) renderConfig();
        });
    }

    function fillSelects() {
        var z = $("dt-zone"), cur = S.zone;
        while (z.options.length > 1) z.remove(1);
        S.config.zones.forEach(function (x) { z.appendChild(new Option(x.name, x._id)); });
        z.value = cur;
        var g = $("dt-group"), gc = S.grp;
        while (g.options.length > 1) g.remove(1);
        S.config.groups.forEach(function (x) { g.appendChild(new Option(x.name, x._id)); });
        g.value = gc;
        var c = $("dt-camera"), cc = S.camera;
        while (c.options.length > 1) c.remove(1);
        devices().forEach(function (dv) {
            if (dv.channels.length > 1) c.appendChild(new Option(dv.name + " (tous les canaux)", dv.key));
            dv.channels.forEach(function (x) { c.appendChild(new Option(x.camera_name + " - " + x.channel_name, x.key)); });
        });
        c.value = cc;
    }

    function loadOverview() {
        var seq = ++S.ovSeq;
        return getJSON(API.overview + "?" + filterParams().toString()).then(function (ov) {
            if (seq !== S.ovSeq) return;  // reponse d'un jour deja quitte
            S.overview = ov;
            renderMasked(ov.masquees || {});
            renderKpis(ov);
            updateBadges(ov);
            renderLive(ov, false);
            drawZones();
            drawCams();
        }).catch(function () { if (seq === S.ovSeq) renderLive(null, true); });
    }

    function loadList(reset) {
        var seq = ++S.seq;
        var p = filterParams();
        p.set("limit", 60);
        if (!reset && S.next) p.set("before", S.next);
        if (reset && !S.items.length) {
            var l = $("dt-list"); l.textContent = "";
            for (var i = 0; i < 4; i++) l.appendChild(el("div", "dt-skel"));
        }
        return getJSON(API.episodes + "?" + p.toString()).then(function (d) {
            if (seq !== S.seq) return;
            if (reset && !isPast()) notifyNew(d.items);
            S.items = reset ? d.items : S.items.concat(d.items);
            S.next = d.next;
            renderList();
        }).catch(function (e) {
            if (seq !== S.seq) return;
            var l = $("dt-list"); l.textContent = "";
            var em = el("div", "dt-empty"); em.appendChild(icon("cloud_off")); em.appendChild(el("div", "", "Chargement impossible (" + e.message + ")."));
            l.appendChild(em);
        });
    }

    function refreshAll() {
        loadOverview();
        loadList(true);
        loadDays();
    }

    // Ce que les filtres cachent sur la periode : annonce, affichable d'un clic
    function renderMasked(m) {
        var box = $("dt-masked");
        box.textContent = "";
        [["hors_planning", "hors planning", "hors planning", function () { S.planning = "all"; $("dt-planning").value = "all"; }],
         ["ecartees", "ecartee par l'IA", "ecartees par l'IA", function () { S.ai = "all"; $("dt-ai").value = "all"; }],
         ["cloturees", "cloturee", "cloturees", function () { S.status = ""; $("dt-status").value = ""; }]].forEach(function (x) {
            if (!m[x[0]]) return;
            var b = el("button", "", m[x[0]].toLocaleString("fr-FR") + " " + x[m[x[0]] > 1 ? 2 : 1]); b.type = "button"; b.title = "Afficher";
            b.addEventListener("click", function () { x[3](); updateFilterCount(); refreshAll(); });
            box.appendChild(b);
        });
        box.hidden = !box.children.length;
        if (!box.hidden) {
            var l = el("span", "dt-masked-l"); l.appendChild(icon("visibility_off")); l.appendChild(document.createTextNode("Masquees :"));
            box.insertBefore(l, box.firstChild);
            box.appendChild(el("span", "dt-masked-h", "cliquer pour afficher"));
        }
    }

    /* ---------------- synthese ---------------- */
    function renderLive(ov, error) {
        var box = $("dt-live"), txt = $("dt-live-text");
        box.className = "dt-live";
        if (error) { box.classList.add("is-error"); txt.textContent = "Hors ligne"; return; }
        if (isPast()) { box.classList.add("is-past"); txt.textContent = periodText(); return; }
        if (ov.totals.active) { box.classList.add("is-alert"); txt.textContent = ov.totals.active + " intrusion" + (ov.totals.active > 1 ? "s" : "") + " en cours"; }
        else { box.classList.add("is-ok"); txt.textContent = "En direct - aucune intrusion en cours"; }
    }

    function kpi(ic, color, n, label, alert) {
        var k = el("div", "dt-kpi" + (alert ? " is-alert" : ""));
        var i = icon(ic); i.style.setProperty("--c", color); k.style.setProperty("--c", color);
        k.appendChild(i);
        var t = el("div");
        t.appendChild(el("div", "dt-kpi-n", String(n)));
        t.appendChild(el("div", "dt-kpi-l", label));
        k.appendChild(t);
        return k;
    }

    function renderKpis(ov) {
        var box = $("dt-kpis");
        box.textContent = "";
        var t = ov.totals;
        box.appendChild(kpi("emergency", "#dc2626", t.active, "en cours", t.active > 0));
        var kn = kpi("mark_email_unread", "#b45309", t["new"], t.doutes ? "a traiter (dont " + t.doutes + " a verifier)" : "a traiter", t["new"] > 0);
        kn.classList.add("is-link"); kn.title = S.status === "new" ? "Toutes les intrusions non cloturees" : "Seulement celles a traiter";
        kn.addEventListener("click", function () {
            S.status = S.status === "new" ? "open" : "new"; $("dt-status").value = S.status; updateFilterCount(); refreshAll();
        });
        box.appendChild(kn);
        box.appendChild(kpi("directions_walk", "#f97316", t.human, "pietons"));
        box.appendChild(kpi("directions_car", "#3b82f6", t.vehicle, "vehicules"));
        // Sans filtre IA, la liste masque les ecartees : le total aussi
        box.appendChild(kpi("shield", "#64748b", S.ai ? t.episodes : t.episodes - t.ecartees, "intrusions"));
        var sp = el("div", "dt-kpi dt-kpi-spark");
        sp.appendChild(el("div", "dt-kpi-l", "Activite : " + periodText().toLowerCase() + (ov.period.step_min < 60 ? " (par " + ov.period.step_min + " min)" : " (par " + ov.period.step_min / 60 + " h)")));
        var n = ov.period.bars, max = 1;
        for (var i = 0; i < n; i++) max = Math.max(max, ov.flow.human[i] + ov.flow.vehicle[i] + ov.flow.other[i]);
        var svg = svgEl("svg", { "class": "dt-spark", viewBox: "0 0 " + n + " 34", preserveAspectRatio: "none" });
        for (var j = 0; j < n; j++) {
            var y = 34;
            [["human", "h"], ["vehicle", "v"], ["other", "o"]].forEach(function (k) {
                var v = ov.flow[k[0]][j];
                if (!v) return;
                var h = 32 * v / max;
                y -= h;
                svg.appendChild(svgEl("rect", { "class": k[1], x: j + 0.12, y: y, width: 0.76, height: h }));
            });
        }
        sp.appendChild(svg);
        box.appendChild(sp);
    }

    /* ---------------- telephone ---------------- */
    var PHONE_MQ = window.matchMedia("(max-width: 820px)");
    function isPhone() { return PHONE_MQ.matches; }

    // Journal replie (ordinateur) : la carte prend toute la largeur
    function feedOff() { return document.body.classList.contains("dt-feed-off"); }
    function setFeed(on, keep) {
        document.body.classList.toggle("dt-feed-off", !on);
        if (keep) try { localStorage.setItem("dt-feed", on ? "1" : "0"); } catch (e) { /* stockage bloque */ }
    }

    function setView(v) {
        document.body.classList.remove("dt-view-list", "dt-view-map", "dt-view-groups");
        document.body.classList.add("dt-view-" + v);
        Array.prototype.forEach.call(document.querySelectorAll("#dt-tabs button"), function (b) { b.classList.toggle("active", b.dataset.view === v); });
        if (v === "map" && map) setTimeout(function () { map.invalidateSize(); }, 50);
        if (v === "groups") renderArmPanel();
    }

    // Fiche, visionneuse ou configuration ouverte : masque la bulle de l'assistant
    function syncSheet() {
        var open = !$("dt-detail").hidden || !$("dt-lightbox").hidden || !$("dt-config").hidden;
        document.body.classList.toggle("dt-sheet-open", open);
    }

    // Nombre de filtres actifs et pastilles pour les retirer un a un
    function updateFilterCount() {
        var box = $("dt-chips"), n = 0;
        box.textContent = "";
        [["grp", "dt-group"], ["zone", "dt-zone"], ["camera", "dt-camera"], ["ai", "dt-ai"], ["planning", "dt-planning"], ["status", "dt-status"]].forEach(function (x) {
            var def = x[0] === "status" ? "open" : "";
            if (S[x[0]] === def) return;
            n++;
            var sel = $(x[1]), o = sel.options[sel.selectedIndex];
            var b = el("button", "dt-chip"); b.type = "button"; b.title = "Retirer ce filtre";
            b.appendChild(el("span", "", o && (o.value || def) ? o.textContent : sel.getAttribute("aria-label")));
            b.appendChild(icon("close"));
            b.addEventListener("click", function () { S[x[0]] = def; sel.value = def; updateFilterCount(); refreshAll(); renderLegend(); });
            box.appendChild(b);
        });
        $("dt-filters-n").textContent = n ? String(n) : "";
    }

    // Badges des onglets et du titre de l'onglet du navigateur
    var baseTitle = document.title;
    function updateBadges(ov) {
        var t = ov.totals, ln = $("dt-tab-list-n"), mn = $("dt-tab-map-n");
        ln.hidden = !t["new"]; ln.textContent = t["new"] > 99 ? "99+" : String(t["new"]);
        mn.hidden = !t.active; mn.textContent = String(t.active);
        var n = t.active || t["new"];
        // "COCKPIT" reste en tete du titre (reperage de l'onglet / de l'appli)
        document.title = baseTitle + (t.active ? " (" + t.active + " en cours)" : n ? " (" + n + ")" : "");
    }

    // Nouvelle intrusion apparue depuis le dernier passage : signalement
    var lastSeenStart = null;
    function notifyNew(items) {
        var newest = items.length ? items[0].started_at : null;
        if (lastSeenStart && newest && newest > lastSeenStart) {
            var fresh = items.filter(function (x) { return x.started_at > lastSeenStart; });
            var ep = fresh[0];
            toast("warning", (fresh.length > 1 ? fresh.length + " nouvelles intrusions - " : "Nouvelle intrusion : ") +
                (TYPE[kind(ep.types)] || TYPE.other).label + " - " + ep.camera_name);
            if (navigator.vibrate) navigator.vibrate([120, 60, 120]);
        }
        if (newest && (!lastSeenStart || newest > lastSeenStart)) lastSeenStart = newest;
    }

    // Glisser a gauche / a droite (photos)
    function onSwipe(node, fn) {
        var x0 = null, y0 = null;
        node.addEventListener("touchstart", function (e) { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
        node.addEventListener("touchend", function (e) {
            if (x0 === null) return;
            var dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
            x0 = null;
            if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.4) fn(dx < 0 ? 1 : -1);
        }, { passive: true });
    }

    function force(g, state, hours) {
        return send("POST", API.groups + "/" + g._id + "/override", { state: state, hours: hours }).then(function (r) {
            toast("success", g.name + " : " + r.state_label);
            return loadConfig();
        }).catch(function (e) { toast("error", e.message); });
    }

    // Onglet Groupes (telephone) : etat, activer / desactiver d'un geste
    var armDur = 4;
    function renderArmPanel() {
        var box = $("dt-armpanel");
        if (!box) return;
        box.textContent = "";
        if (!S.config.groups.length) {
            var em = el("div", "dt-empty");
            em.appendChild(icon("shield_lock"));
            em.appendChild(el("div", "", "Aucun groupe. Toutes les cameras en detection sont actives en permanence."));
            em.appendChild(el("div", "dt-help", "Les groupes et leurs programmes se creent depuis un ordinateur (bouton Configurer)."));
            box.appendChild(em);
            return;
        }
        var dur = el("div", "dt-arm-dur");
        dur.appendChild(el("span", "", "Duree du forcage"));
        var seg = el("div", "dt-seg");
        [[1, "1 h"], [4, "4 h"], [12, "12 h"], [24, "24 h"]].forEach(function (d) {
            var b = el("button", armDur === d[0] ? "active" : "", d[1]); b.type = "button";
            b.addEventListener("click", function () { armDur = d[0]; renderArmPanel(); });
            seg.appendChild(b);
        });
        dur.appendChild(seg);
        box.appendChild(dur);
        S.config.groups.forEach(function (g) {
            var c = el("div", "dt-arm-card " + (g.armed ? "is-on" : "is-off"));
            var h = el("div", "dt-arm-head");
            var sw = el("span", "sw"); sw.style.background = gColor(g); h.appendChild(sw);
            h.appendChild(el("b", "", g.name));
            h.appendChild(stateChip(g));
            c.appendChild(h);
            c.appendChild(el("div", "dt-arm-label", g.state_label + (!g.armed && g.dropped_today ? " - " + g.dropped_today + " detection(s) hors planning aujourd'hui (gardees sans alerte)" : "")));
            var acts = el("div", "dt-arm-actions");
            var on = el("button", "dt-btn is-arm"); on.type = "button";
            on.appendChild(icon("notifications_active")); on.appendChild(document.createTextNode("Activer " + armDur + " h"));
            on.addEventListener("click", function () { force(g, "on", armDur); });
            var off = el("button", "dt-btn is-disarm"); off.type = "button";
            off.appendChild(icon("notifications_off")); off.appendChild(document.createTextNode("Desactiver " + armDur + " h"));
            off.addEventListener("click", function () {
                showConfirmToast("Desactiver " + g.name + " pendant " + armDur + " h ? Plus aucune alerte ; les detections restent dans le journal, hors planning.", { okLabel: "Desactiver", type: "warning" })
                    .then(function (ok) { if (ok) force(g, "off", armDur); });
            });
            acts.appendChild(on); acts.appendChild(off);
            c.appendChild(acts);
            var cams = el("div", "dt-arm-cams");
            g.members.forEach(function (m) {
                var ch = chanByKey(m.key);
                if (!ch) return;
                var r = el("div"); var dot = el("i"); dot.style.background = ch.armed ? "#16a34a" : "#94a3b8";
                r.appendChild(dot); r.appendChild(el("span", "", ch.camera_name + " - " + ch.channel_name));
                cams.appendChild(r);
            });
            c.appendChild(cams);
            var links = el("div", "dt-arm-links");
            if (g.source === "override") {
                var cancel = el("button", "dt-link-btn", "Revenir au programme"); cancel.type = "button";
                cancel.addEventListener("click", function () { force(g, null, 0); });
                links.appendChild(cancel);
            }
            var see = el("button", "dt-link-btn", "Voir ses intrusions"); see.type = "button";
            see.addEventListener("click", function () {
                S.grp = g._id; $("dt-group").value = g._id; S.status = "open"; $("dt-status").value = "open";
                updateFilterCount(); refreshAll(); setView("list");
            });
            links.appendChild(see);
            c.appendChild(links);
            box.appendChild(c);
        });
        box.appendChild(el("p", "dt-help", "Un forcage prend le pas sur le programme horaire jusqu'a son echeance. Le programme se modifie depuis un ordinateur (bouton Configurer)."));
    }

    /* ---------------- activation des groupes ---------------- */
    function stateChip(g) {
        var forced = g.source === "override";
        var s = el("span", "dt-gstate " + (g.armed ? "is-on" : "is-off") + (forced ? " is-forced" : ""));
        s.appendChild(icon(g.armed ? "notifications_active" : "notifications_off"));
        s.appendChild(document.createTextNode(g.armed ? "Active" : "Desactive"));
        return s;
    }



    /* ---------------- flux ---------------- */
    /* ---------------- verification IA locale ---------------- */
    var AI_LABEL = { personne: "une personne", vehicule: "un vehicule", vehicule_arret: "un vehicule gare : l'IA voit juste, mais il ne bouge pas", velo: "un velo", oiseau: "un oiseau",
                     animal: "un animal", objet: "un objet", rien: "rien", panneau: "un panneau",
                     branche: "des branches", reflet: "un reflet", sol: "un sol vide", grillage: "un grillage" };
    var AI_NAME = { personne: "Personne", vehicule: "Vehicule", velo: "Velo", oiseau: "Oiseau", animal: "Animal",
                    panneau: "Panneau", branche: "Branches", reflet: "Reflet", sol: "Sol vide", grillage: "Grillage", objet: "Objet" };
    var AI_COLOR = { personne: "#16a34a", vehicule: "#2563eb", velo: "#16a34a" };
    // Cadres trouves par le detecteur de l'IA sur cette photo (hors "objet",
    // trop vague : un frisbee pour une corneille)
    // Chaque cadre garde son index k dans ai.detections (cle des retours de
    // l'operateur, det_fb) et un numero n affiche (1, 2...) commun au cadre
    // et a sa ligne de retour
    // Le cadre qui est la cible de la camera (p.answer.k, choisi par le
    // serveur : detection._target_det) est TOUJOURS dessine, meme sous 20 %
    function aiBoxes(p) {
        var out = [], tk = p.answer ? p.answer.k : null;
        ((p.ai && p.ai.detections) || []).forEach(function (d, k) {
            if (d.box && d.category !== "objet" && (d.conf >= 0.2 || k === tk)) out.push({ k: k, n: out.length + 1, d: d });
        });
        return out;
    }
    var DET_FB_TXT = { juste: "juste", faux: "faux", personne: "-> personne", vehicule: "-> vehicule" };
    // r : portion de la photo affichee (zoom), en fractions
    function aiBoxEl(it, r, p) {
        var d = it.d, fb = p && p.det_fb && p.det_fb[it.k];
        var bx = el("div", "dt-box dt-box-ai" + (fb ? " is-fb is-fb-" + (fb.verdict === "juste" || fb.verdict === "faux" ? fb.verdict : "reclass") : ""));
        bx.dataset.k = it.k;
        bx.style.left = ((d.box.x - r.x) / r.w * 100) + "%"; bx.style.top = ((d.box.y - r.y) / r.h * 100) + "%";
        bx.style.width = (d.box.w / r.w * 100) + "%"; bx.style.height = (d.box.h / r.h * 100) + "%";
        bx.style.setProperty("--bc", AI_COLOR[d.category] || "#7c3aed");
        // Juste un numero (le detail est dans la liste et en infobulle) : les
        // etiquettes longues se chevauchaient quand les cadres sont proches
        // Cadre IA qui EST la cible de la camera : pastille cerclee d'orange
        var isTgt = p && p.answer && p.answer.k === it.k;
        var num = el("span", "dt-box-num" + (isTgt ? " is-target" : ""), String(it.n));
        num.title = "IA " + it.n + " : " + (AI_NAME[d.category] || d.category).toLowerCase() + " " + Math.round(d.conf * 100) + " %" +
            (fb ? " (" + (DET_FB_TXT[fb.verdict] || fb.verdict) + ")" : "") +
            (isTgt ? " - c'est la cible de la camera (cadre orange)" : "");
        bx.appendChild(num);
        // Clic sur le cadre : amene a sa ligne de retour (fiche)
        bx.addEventListener("click", function (e) {
            var row = document.querySelector('#dt-detail-body .dt-detfb-row[data-k="' + it.k + '"]');
            if (!row || bx.closest("#dt-lightbox")) return;
            e.stopPropagation();
            var det = row.closest("details"); if (det) det.open = true;
            row.scrollIntoView({ block: "nearest" });
            row.classList.remove("is-flash"); void row.offsetWidth; row.classList.add("is-flash");
        });
        return bx;
    }
    // Retour sur les cadres du detecteur (pointilles) d'une photo : juste,
    // faux, ou autre classe. Exemples pour reentrainer le detecteur.
    // Cadres a juger a part : tous SAUF celui qui est la cible de la camera
    // (p.answer.k), juge par la reponse "c'est quoi ?" de la photo
    function targetBox(p) {
        var tk = p.answer && p.answer.k;
        return tk == null ? null : aiBoxes(p).filter(function (it) { return it.k === tk; })[0] || null;
    }
    function detOthers(p) {
        var tk = p.answer && p.answer.k;
        return aiBoxes(p).filter(function (it) { return it.k !== tk; });
    }
    function detFeedback(g, p, idx) {
        var items = detOthers(p);
        var wrap = el("div", "dt-detfb");
        wrap.appendChild(el("span", "dt-ai-vote-q", "Autres cadres de l'IA (pointilles, hors cible de la camera) : juste ou faux ?"));
        items.forEach(function (it) {
            var d = it.d, fb = (p.det_fb && p.det_fb[it.k]) || null;
            var row = el("div", "dt-detfb-row"); row.dataset.k = it.k;
            row.appendChild(el("span", "dt-detfb-n", String(it.n)));
            row.appendChild(el("span", "dt-detfb-lab", (AI_NAME[d.category] || d.category) + " " + Math.round(d.conf * 100) + " %"));
            var other = d.category === "personne" ? "vehicule" : "personne";
            [["juste", "Juste"], ["faux", "Faux"], [other, "C'est " + (other === "personne" ? "une personne" : "un vehicule")]].forEach(function (o) {
                var on = fb && fb.verdict === o[0];
                var b = el("button", "chip dt-detfb-btn is-" + (o[0] === "juste" || o[0] === "faux" ? o[0] : "reclass") + (on ? " is-on" : ""), o[1]);
                b.type = "button";
                b.title = on ? "Retirer mon retour" : o[0] === "faux" ? "Il n'y a ni personne ni vehicule dans ce cadre" : "";
                b.addEventListener("click", function () { sendDetFeedback(g, p, idx, it.k, on ? null : o[0]); });
                row.appendChild(b);
            });
            // Survol : le cadre correspondant ressort sur la photo et le zoom
            row.addEventListener("mouseenter", function () { hlBox(it.k, true); });
            row.addEventListener("mouseleave", function () { hlBox(it.k, false); });
            wrap.appendChild(row);
        });
        wrap.appendChild(el("span", "dt-detfb-hint", "Une cible ratee par l'IA ? \"Indiquer personne / vehicule\" pour la dessiner."));
        return wrap;
    }
    // Ecarte les numeros des cadres IA qui se chevauchent (entre eux ou avec
    // l'etiquette de la camera) : decalage horizontal, apres mise en page
    function spreadNums(root) {
        var placed = Array.prototype.map.call(root.querySelectorAll(".dt-box:not(.dt-box-ai) > .dt-box-tag"), function (t) {
            return t.getBoundingClientRect();
        });
        root.querySelectorAll(".dt-box-num").forEach(function (n) {
            n.style.transform = "";
            var r = n.getBoundingClientRect(), dx = 0;
            if (!r.width) return;
            for (var guard = 0; guard < 12; guard++) {
                var hit = placed.filter(function (q) {
                    return r.left + dx < q.right && r.right + dx > q.left && r.top < q.bottom && r.bottom > q.top;
                })[0];
                if (!hit) break;
                dx = hit.right - r.left + 2;
            }
            if (dx) n.style.transform = "translateX(" + dx + "px)";
            placed.push({ left: r.left + dx, right: r.right + dx, top: r.top, bottom: r.bottom });
        });
    }
    function spreadWhenReady(root, im) {
        function go() { requestAnimationFrame(function () { spreadNums(root); }); }
        if (im.complete && im.naturalWidth) go(); else im.addEventListener("load", go);
    }
    function hlBox(k, on) {
        document.querySelectorAll('#dt-detail-body .dt-box-ai[data-k="' + k + '"]').forEach(function (b) { b.classList.toggle("is-hl", on); });
    }
    function sendDetFeedback(g, p, idx, k, verdict) {
        send("POST", API.episodes + "/" + g.ep.id + "/photos/" + idx + "/detections/" + k, { photo: p.photo, verdict: verdict }).then(function (r) {
            p.det_fb = p.det_fb || {};
            if (r.fb) p.det_fb[k] = r.fb; else delete p.det_fb[k];
            if (gallery === g && g.idx === idx) g.render();
            toast("success", verdict ? "Retour enregistre, merci" : "Retour retire");
        }).catch(function (e) { toast("error", e.message); });
    }
    var LABEL_CAT = {
        personne: { label: "Personne", icon: "directions_walk", color: "#16a34a" },
        vehicule: { label: "Vehicule", icon: "directions_car", color: "#2563eb" },
    };
    // Cadres poses par l'operateur (verite terrain pour l'entrainement)
    function labelBoxEl(b, r, by) {
        var c = LABEL_CAT[b.category] || LABEL_CAT.personne;
        var bx = el("div", "dt-box dt-box-label");
        bx.style.left = ((b.x - r.x) / r.w * 100) + "%"; bx.style.top = ((b.y - r.y) / r.h * 100) + "%";
        bx.style.width = (b.w / r.w * 100) + "%"; bx.style.height = (b.h / r.h * 100) + "%";
        bx.style.setProperty("--bc", c.color);
        var t = el("span", "dt-box-tag", "verifie : " + c.label.toLowerCase());
        if (by) t.title = "Indique par " + by;
        bx.appendChild(t);
        return bx;
    }

    // Editeur : l'operateur dessine ou est la personne / le vehicule sur une
    // photo (souris ou doigt), plusieurs cadres possibles, loupe pour les
    // petites cibles. "Rien sur cette photo" enregistre une liste vide.
    function openAnnotator(ep, idx, onSaved) {
        var p = ep.photos[idx];
        var boxes = ((p.label && p.label.boxes) || []).map(function (b) { return { x: b.x, y: b.y, w: b.w, h: b.h, category: b.category }; });
        var cat = "personne", zoomed = false, nat = null;
        var ov = el("div", "dt-annot");
        var panel = el("div", "dt-annot-panel");
        ov.appendChild(panel);
        var head = el("div", "dt-annot-head");
        head.appendChild(el("b", "", "Ou est la cible ?"));
        head.appendChild(el("span", "", "Choisis Personne ou Vehicule, puis trace un cadre autour avec la souris ou le doigt. Plusieurs cadres possibles ; touche un cadre pour le supprimer."));
        panel.appendChild(head);

        var tools = el("div", "dt-annot-tools");
        var seg = el("div", "dt-annot-cats");
        Object.keys(LABEL_CAT).forEach(function (k) {
            var b = el("button", "dt-annot-cat"); b.type = "button"; b.dataset.cat = k;
            b.style.setProperty("--cc", LABEL_CAT[k].color);
            b.appendChild(icon(LABEL_CAT[k].icon)); b.appendChild(el("span", "", LABEL_CAT[k].label));
            b.addEventListener("click", function () { cat = k; syncTools(); });
            seg.appendChild(b);
        });
        tools.appendChild(seg);
        var zb = el("button", "dt-btn"); zb.type = "button";
        zb.addEventListener("click", function () { zoomed = !zoomed; layout(); syncTools(); });
        if (p.rect) tools.appendChild(zb);
        panel.appendChild(tools);

        var stage = el("div", "dt-annot-stage");
        var im = document.createElement("img"); im.alt = ""; im.draggable = false;
        var layer = el("div", "dt-annot-layer");
        stage.appendChild(im); stage.appendChild(layer);
        panel.appendChild(stage);

        var foot = el("div", "dt-annot-foot");
        var none = el("button", "dt-btn"); none.type = "button";
        none.appendChild(icon("block")); none.appendChild(document.createTextNode("Rien sur cette photo"));
        var cancel = el("button", "dt-btn"); cancel.type = "button"; cancel.textContent = "Annuler";
        var save = el("button", "dt-btn dt-btn-primary"); save.type = "button";
        foot.appendChild(none); foot.appendChild(el("span", "dt-annot-sp")); foot.appendChild(cancel); foot.appendChild(save);
        panel.appendChild(foot);

        function region() {
            if (!zoomed || !p.rect || !nat) return { x: 0, y: 0, w: 1, h: 1 };
            return zoomRegion(p.rect, nat.w / nat.h, nat.w / nat.h);
        }
        function layout() {
            if (!nat) return;
            var r = region();
            var ratio = (r.w * nat.w) / (r.h * nat.h);
            var maxW = Math.min(window.innerWidth - 48, 1200), maxH = window.innerHeight - 260;
            var w = Math.min(maxW, maxH * ratio);
            stage.style.width = w + "px"; stage.style.height = (w / ratio) + "px";
            im.style.width = (100 / r.w) + "%";
            im.style.left = (-r.x / r.w * 100) + "%";
            im.style.top = (-r.y / r.h * 100) + "%";
            draw();
        }
        function draw(tmp) {
            var r = region();
            layer.textContent = "";
            boxes.concat(tmp ? [tmp] : []).forEach(function (b, i) {
                var bx = labelBoxEl(b, r);
                if (b !== tmp) {
                    bx.classList.add("is-editable");
                    bx.title = "Supprimer ce cadre";
                    bx.addEventListener("pointerdown", function (e) { e.stopPropagation(); });
                    bx.addEventListener("click", function (e) { e.stopPropagation(); boxes.splice(i, 1); draw(); syncTools(); });
                }
                layer.appendChild(bx);
            });
        }
        function syncTools() {
            Array.prototype.forEach.call(seg.children, function (b) { b.classList.toggle("is-on", b.dataset.cat === cat); });
            zb.textContent = "";
            zb.appendChild(icon(zoomed ? "zoom_out" : "zoom_in"));
            zb.appendChild(document.createTextNode(zoomed ? "Vue entiere" : "Loupe sur la cible"));
            save.textContent = boxes.length ? "Enregistrer (" + boxes.length + " cadre" + (boxes.length > 1 ? "s" : "") + ")" : "Enregistrer";
            save.disabled = !boxes.length;
        }
        // Dessin : coordonnees ramenees a la photo entiere (0-1)
        var start = null;
        function pt(e) {
            var b = stage.getBoundingClientRect(), r = region();
            var fx = Math.min(1, Math.max(0, (e.clientX - b.left) / b.width));
            var fy = Math.min(1, Math.max(0, (e.clientY - b.top) / b.height));
            return { x: r.x + fx * r.w, y: r.y + fy * r.h };
        }
        function rectOf(a, b) {
            return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y), category: cat };
        }
        stage.addEventListener("pointerdown", function (e) {
            if (e.button !== undefined && e.button !== 0) return;
            start = pt(e);
            stage.setPointerCapture(e.pointerId);
            e.preventDefault();
        });
        stage.addEventListener("pointermove", function (e) { if (start) draw(rectOf(start, pt(e))); });
        stage.addEventListener("pointerup", function (e) {
            if (!start) return;
            var b = rectOf(start, pt(e));
            start = null;
            if (b.w > 0.004 && b.h > 0.004) boxes.push(b);
            draw(); syncTools();
        });
        stage.addEventListener("pointercancel", function () { start = null; draw(); });

        function close() { window.removeEventListener("resize", layout); document.removeEventListener("keydown", onKey, true); ov.remove(); }
        function onKey(e) { if (e.key === "Escape") { e.stopPropagation(); close(); } }
        function submit(list) {
            save.disabled = none.disabled = true;
            send("POST", API.episodes + "/" + ep.id + "/photos/" + idx + "/label", { photo: p.photo, boxes: list }).then(function (r) {
                p.label = r.label;
                if (r.ai) ep.ai = r.ai;
                toast("success", list.length ? "Cible enregistree, merci : elle servira a entrainer l'IA" : "Enregistre : rien sur cette photo");
                close();
                if (onSaved) onSaved(r);
            }).catch(function (e) { save.disabled = none.disabled = false; toast("error", e.message); });
        }
        save.addEventListener("click", function () { submit(boxes); });
        none.addEventListener("click", function () { submit([]); });
        cancel.addEventListener("click", close);
        ov.addEventListener("click", function (e) { if (e.target === ov) close(); });
        window.addEventListener("resize", layout);
        document.addEventListener("keydown", onKey, true);
        im.addEventListener("load", function () { nat = { w: im.naturalWidth, h: im.naturalHeight }; layout(); });
        im.src = p.photo;
        syncTools();
        document.body.appendChild(ov);
    }
    // Re-rend le bloc "Verification IA" de la fiche ouverte et la carte de la liste
    function refreshAi(ep) {
        var old = document.querySelector("#dt-detail-body .dt-ai");
        if (old && S.openId === ep.id) old.replaceWith(aiPanel(ep));
        S.items.forEach(function (x) { if (x.id === ep.id) x.ai = ep.ai; });
        renderList();
    }
    function pct(x) { return x != null ? " (" + Math.round(x * 100) + " %)" : ""; }
    // LA reponse de l'IA, une seule, sur la CIBLE SIGNALEE (cadre orange) :
    // calculee par le serveur (detection._ai_answer). Personne / vehicule
    // trouve dans le cadre, sinon ce que voit l'avis (grillage, oiseau...).
    // Les autres cadres en pointilles (voiture garee a cote...) n'y comptent
    // pas. holder : une photo (p.answer) ou le verdict d'episode (ai.answer).
    function aiAnswer(holder) {
        return (holder && holder.answer) || null;
    }
    var ANSWER_SRC = { detecteur: "cadre IA qui coincide avec le cadre orange", avis: "avis sur la zone AUTOUR du cadre orange, aucun cadre IA ne coincide" };
    // "vehicule 97 %", ou "vehicule a cote du cadre" : l'avis porte alors sur un
    // voisin, son pourcentage ne dit rien du cadre orange (answer.hors)
    function ansText(t) {
        if (!t) return "rien";
        return (AI_NAME[t.label] || t.label).toLowerCase() + (t.hors ? " a cote du cadre" : " " + Math.round(t.p * 100) + " %");
    }
    function aiDetail(ai, ans) {
        if (!ai && !ans) return "";
        return "Reponse sur la cible du cadre orange" + (ans ? " (" + (ANSWER_SRC[ans.src] || ans.src) + ")" : "") +
            ". Avis : " + (((ai && ai.guess) || []).slice(0, 2).map(function (g) { return (AI_NAME[g.label] || g.label).toLowerCase() + " " + Math.round(g.p * 100) + " %"; }).join(", ") || "-") +
            ". Les cadres en pointilles hors du cadre orange ne comptent pas.";
    }
    function aiBadge(ai) {
        if (!ai || !ai.status) return null;
        var t = aiAnswer(ai);
        var lab = ansText(t);
        var d = aiDoubt(ai);
        if (d) return badge("dt-b-ai-doubt", "help", "A verifier : " + (AI_NAME[d.label] || d.label).toLowerCase() + " " + Math.round(d.p * 100) + " % ?");
        if (ai.status === "filtered") return badge("dt-b-ai-filtered", "filter_alt", "Filtree IA : " + lab);
        if (ai.status === "confirmed" && t && t.hors) return badge("dt-b-ai-doubt", "help", "IA : " + lab);
        if (ai.status === "confirmed") return badge("dt-b-ai-confirmed", "verified", "IA : " + lab);
        return badge("dt-b-ai-unverified", "help", "Non verifiee");
    }
    // Verdict + avis de l'operateur (pouce). Les avis servent a regler le
    // seuil du filtre et a constituer un jeu d'entrainement.
    function aiPanel(ep) {
        var ai = ep.ai || {};
        var doubt = aiDoubt(ai);
        var box = el("div", "dt-ai" + (ai.status ? " is-" + ai.status : "") + (doubt ? " is-doubt" : ""));
        var v = el("div", "dt-ai-verdict");
        var txt, top = aiAnswer(ai);
        var seen = top ? (AI_LABEL[top.label] || top.label) + pct(top.p) : "rien";
        v.title = aiDetail(ai, top);
        if (doubt) {
            v.appendChild(icon("help"));
            txt = "Filtree, mais a verifier : l'avis IA voit " + (AI_LABEL[doubt.label] || doubt.label) + pct(doubt.p) +
                  " alors que le detecteur n'a vu ni personne ni vehicule. Aucune alerte envoyee.";
        } else if (ai.status === "filtered") {
            v.appendChild(icon("filter_alt"));
            txt = "Filtree : l'IA voit surtout " + seen + ", pas de personne ni de vehicule. Aucune alerte envoyee.";
        } else if (ai.status === "confirmed") {
            v.appendChild(icon("verified"));
            txt = (top && top.hors ? "Confirmee a cause d'" + (AI_LABEL[top.label] || top.label) + " a cote : rien de reconnu DANS le cadre orange"
                : "Confirmee : l'IA voit " + seen) +
                (ep.armed === false ? ". Hors planning : pas d'alerte." : ". Alerte envoyee.");
        } else {
            v.appendChild(icon("help"));
            var snapOnly = ep.photos && ep.photos.length && ep.photos.every(function (p) { return p.snapshot; });
            txt = "Non verifiee" + (snapOnly ? " (la camera n'envoie pas de photo, capture Cockpit juste apres)" : ai.reason ? " (" + ai.reason + ")" : "") +
                (ep.armed === false ? ". Hors planning : pas d'alerte." : " : alerte envoyee sans verification.");
        }
        if (ai.status === "filtered" && ep.armed === false) txt = txt.replace("Aucune alerte envoyee.", "Hors planning : pas d'alerte de toute facon.");
        v.appendChild(el("span", "", txt));
        box.appendChild(v);
        if (!ai.status) return box;
        // Sans aucune photo (ni de la camera ni capture de secours) : rien a
        // regarder, donc pas de question sur le cadre orange
        if (!ep.photos || !ep.photos.length) {
            box.appendChild(el("span", "dt-ai-vote-q", "Pas de photo pour cette intrusion : pas de reponse possible pour entrainer l'IA."));
            return box;
        }
        var vote = truthPicker(ep);
        // Personne / vehicule rate par le filtre : montrer ou etait la cible
        if (ai.status === "filtered" && ai.vote === "down" && ep.photos && ep.photos.length) {
            var lb = el("button", "dt-btn dt-btn-primary dt-annot-open"); lb.type = "button";
            lb.appendChild(icon("ads_click"));
            lb.appendChild(document.createTextNode("Indiquer ou est la personne ou le vehicule"));
            lb.addEventListener("click", function () {
                var i = gallery && gallery.ep === ep ? gallery.idx : ep.photos.length - 1;
                openAnnotator(ep, i, function () { if (gallery && gallery.ep === ep) gallery.render(); refreshAi(ep); });
            });
            vote.appendChild(lb);
        }
        box.appendChild(vote);
        return box;
    }

    // 2e avis : Qwen4 sur la VM d'Alfred (intrusion_vlm.py), en observation
    var VLM_NAME = { objet: "un objet", rien: "rien de particulier" };
    function vlmPanel(ep) {
        var v = ep.vlm || {}, st = ep.ai && ep.ai.status, juge = st === "confirmed" || st === "filtered";
        var non = v.state === "ok" && juge && (st === "confirmed") !== !!v.reel;
        var sec = el("div", "dt-motion" + (non ? " is-immobile" : ""));
        sec.appendChild(el("h4", "dt-sec", "2e avis, Qwen (en observation)"));
        if (v.state !== "ok") {
            sec.appendChild(el("div", "dt-help", v.state ? "Pas d'avis : " + (v.reason || "raison inconnue") + "."
                : "Qwen regarde ce qu'il y a dans le cadre orange. Automatique pour les nouvelles alertes."));
            var b = el("button", "dt-btn"); b.type = "button";
            b.appendChild(icon("visibility")); b.appendChild(document.createTextNode(v.state ? "Redemander l'avis de Qwen" : "Demander l'avis de Qwen"));
            b.addEventListener("click", function () {
                b.disabled = true; b.lastChild.textContent = "Qwen regarde la photo...";
                send("POST", API.episodes + "/" + ep.id + "/vlm", {}).then(function (r) { ep.vlm = r.vlm; sec.replaceWith(vlmPanel(ep)); })
                    .catch(function (e) { toast("error", e.message); sec.replaceWith(vlmPanel(ep)); });
            });
            sec.appendChild(b);
            return sec;
        }
        sec.appendChild(el("div", "", "Dans le cadre orange : " + (VLM_NAME[v.cible] || AI_LABEL[v.cible] || v.cible) +
            (v.sur != null ? " (" + v.sur + " %)" : "") + (v.description ? ". " + v.description.replace(/\.$/, "") : "") + "."));
        if (juge) sec.appendChild(el("div", "dt-help", non ? "Pas d'accord avec l'IA locale, qui " + (st === "confirmed" ? "a confirme l'alerte." : "l'a filtree.") + " Cet avis ne change rien pour l'instant."
            : "D'accord avec l'IA locale."));
        return sec;
    }

    // 2e photo d'une alerte vehicule (intrusion_motion.py), en observation :
    // elle ne retient encore aucune alerte
    function motionPanel(ep) {
        var m = ep.motion, sec = el("div", "dt-motion is-" + m.state);
        sec.appendChild(el("h4", "dt-sec", "Le vehicule bouge-t-il ? (en observation)"));
        var s = m.delay_s != null ? String(m.delay_s).replace(".", ",") + " s apres" : "";
        sec.appendChild(el("div", "", m.state === "immobile" ? "A l'arret : rien n'a bouge " + s + ". L'alerte est partie quand meme (observation)."
            : m.state === "bouge" ? (m.reason ? m.reason.charAt(0).toUpperCase() + m.reason.slice(1) + " " : "L'image a change ") + s + " : l'alerte reste."
            : "Non verifie : " + (m.reason || "raison inconnue") + ". L'alerte reste."));
        if (m.thumb) {
            var first = ep.photos.filter(function (p) { return ep.ai && p.photo === ep.ai.photo; })[0];
            var row = el("div", "dt-motion-photos");
            // Visionneuse de la fiche, sur ces deux photos : les fleches passent de
            // l'une a l'autre, avec le meme cadre orange pour comparer
            var duo = [];
            if (first && first.thumb) duo.push(Object.assign({}, first, { cap: "A l'alerte" }));
            duo.push({ photo: m.photo, thumb: m.thumb, cap: s, rect: first && first.rect, type: first && first.type });
            duo.forEach(function (x, i) {
                var b = el("button"); b.type = "button"; b.title = "Agrandir et comparer";
                var im = el("img"); im.src = x.thumb; im.alt = x.cap; b.appendChild(im); b.appendChild(el("span", "", x.cap));
                b.addEventListener("click", function () { openLightbox(duo, i, "scene"); });
                row.appendChild(b);
            });
            sec.appendChild(row);
        }
        return sec;
    }

    // Envoi aux tablettes (intrusion_dispatch) : etat de la fiche et des
    // propositions, ou bouton "Envoyer a une patrouille"
    var FD_LABELS = { sent: "Envoyee aux tablettes", grouped: "Ajoutee a la fiche en cours de cette camera",
                      pc_org: "Fiche creee pour le PC Org (pas de proposition aux tablettes)" };
    var FD_ANSWERS = { accepted: "acceptee", refused: "refusee", timeout: "sans reponse" };
    function fieldDispatchPanel(ep) {
        var sec = el("div", "dt-fd");
        sec.appendChild(el("h4", "dt-sec", "Patrouille"));
        var fd = ep.field_dispatch;
        if (fd) {
            sec.appendChild(el("div", "", (FD_LABELS[fd.state] || fd.state) + (fd.reason ? " (" + fd.reason + ")" : "") +
                (fd.by ? ", par " + fd.by : "") + (fd.at ? " " + ago(fd.at) : "")));
            var line = fd.closed ? "Fiche close" : fd.unit ? "Unite engagee : " + fd.unit
                : fd.current ? "Proposee a " + fd.current + "..." : fd.dispatch_state === "queued" ? "Personne n'a accepte : file du service Securite" : "";
            if (line) sec.appendChild(el("div", "dt-help", line));
            if (fd.attempts && fd.attempts.length) {
                sec.appendChild(el("div", "dt-help", fd.attempts.map(function (a) { return a.device_name + " : " + (FD_ANSWERS[a.answer] || a.answer); }).join(" - ")));
            }
            if (fd.fiche_id) sec.appendChild(el("div", "dt-help", "Fiche de main courante " + fd.fiche_id.slice(0, 8)));
            return sec;
        }
        sec.appendChild(el("p", "dt-help", "Fiche a la position de la camera, photo jointe, proposee a la tablette la plus proche (reglage d'envoi du groupe de la camera)."));
        var b = el("button", "dt-btn dt-btn-primary"); b.type = "button";
        b.appendChild(icon("directions_run")); b.appendChild(document.createTextNode("Envoyer a une patrouille"));
        b.addEventListener("click", function () {
            b.disabled = true;
            send("POST", API.episodes + "/" + ep.id + "/send-field", {}).then(function (r) {
                toast(r.ok ? "success" : "warning", FD_LABELS[r.code] || r.code);
                openDetail(ep.id);
            }).catch(function (e) { b.disabled = false; toast("error", e.message); });
        });
        sec.appendChild(b);
        return sec;
    }

    // Avis de l'operateur = clic sur une pilule : ce qu'est VRAIMENT la cible
    // signalee par la camera. Les propositions de l'IA d'abord (avec leur
    // pourcentage), puis les autres categories ; second clic = retire l'avis.
    // Le pouce (l'IA a eu raison ou non) est deduit cote serveur.
    var TRUTHS = ["personne", "vehicule", "vehicule_arret", "velo", "animal", "oiseau", "panneau", "branche", "reflet", "sol", "grillage", "rien"];
    var TRUTH_NAME = { vehicule_arret: "Vehicule a l'arret", sol: "Sol / ombre", rien: "Rien" };
    // " (photo N / M)" : la photo qui a decide (ai.photo), comme le compteur de la galerie
    function decisionPhotoNo(ep) {
        var dp = ep.ai && ep.ai.photo;
        if (!dp || !ep.photos) return "";
        for (var i = 0; i < ep.photos.length; i++) {
            if (ep.photos[i].photo === dp) return " (photo " + (i + 1) + " / " + ep.photos.length + ")";
        }
        return "";
    }
    function truthPicker(ep) {
        var ai = ep.ai || {};
        var wrap = el("div", "dt-ai-vote");
        var dp = (ep.photos || []).filter(function (p) { return ai.photo && p.photo === ai.photo; })[0] || (ep.photos || [])[0];
        if (dp && !dp.rect) {
            wrap.appendChild(el("span", "dt-ai-vote-q", "La camera n'a pas indique ou etait la cible sur cette photo : qu'est-ce qui a declenche l'alerte ? Clique la bonne reponse : ca entraine l'IA."));
        } else wrap.appendChild(el("span", "dt-ai-vote-q", ep.photos && ep.photos.length > 1
            ? "Pour l'intrusion : dans le cadre orange de la photo qui a declenche l'alerte" + decisionPhotoNo(ep) +
              ", c'est quoi ? Chaque photo a aussi sa propre reponse, sous le zoom."
            : "Qu'est-ce que la cible signalee (cadre orange) ? Clique la bonne reponse : ca entraine l'IA."));
        wrap.appendChild(truthRow(ai, ai.answer, ai.truth, "Retirer mon avis", function (lab, on) { sendTruth(ep, on ? null : lab); }));
        if (ai.truth || ai.vote) {
            var by = el("div", "dt-ai-vote-by");
            by.appendChild(document.createTextNode(
                (ai.truth ? "Reponse : " + (TRUTH_NAME[ai.truth] || AI_NAME[ai.truth] || ai.truth) + " - IA " + (ai.vote === "up" ? "juste" : "trompee")
                          : "Ancien avis : " + (ai.vote === "up" ? "bien vu" : "erreur")) +
                (ai.vote_by ? ", par " + ai.vote_by + " " + ago(ai.vote_at) : "")));
            wrap.appendChild(by);
            if (ai.truth) {
                var nr = el("div", "dt-truth-note");
                var inp = document.createElement("input");
                inp.type = "text"; inp.maxLength = 300; inp.placeholder = "Commentaire (facultatif) : ex. renard derriere le grillage";
                inp.value = ai.note || "";
                var sb = el("button", "dt-btn", "Enregistrer"); sb.type = "button";
                sb.addEventListener("click", function () { sendTruth(ep, ai.truth, inp.value); });
                inp.addEventListener("keydown", function (e) { if (e.key === "Enter") sendTruth(ep, ai.truth, inp.value); });
                nr.appendChild(inp); nr.appendChild(sb);
                wrap.appendChild(nr);
            }
        }
        return wrap;
    }
    // Pilules de reponse : la reponse de l'IA en tete, SEULE avec un
    // pourcentage (marquee "IA"), puis les autres dans l'ordre de l'avis
    function truthRow(ai, ans, current, retireTitle, onPick) {
        var pcts = {};
        ((ai && ai.guess) || []).forEach(function (g) { pcts[g.label] = g.p; });
        // Juste apres "Vehicule" : meme objet, seul le mouvement change
        pcts.vehicule_arret = ans && ans.label === "vehicule" ? 2 : (pcts.vehicule || 0) - 1e-6;
        var ranked = TRUTHS.slice().sort(function (a, b) {
            if (ans && a === ans.label) return -1;
            if (ans && b === ans.label) return 1;
            return (pcts[b] || 0) - (pcts[a] || 0);
        });
        var row = el("div", "dt-ai-guess dt-truths");
        ranked.forEach(function (lab) {
            var on = current === lab, isAns = ans && !ans.hors && ans.label === lab;
            var b = el("button", "chip dt-truth" + (on ? " is-on" : "") + (isAns ? " is-ai" : "")); b.type = "button";
            b.setAttribute("aria-pressed", on ? "true" : "false");
            b.textContent = (TRUTH_NAME[lab] || AI_NAME[lab] || lab) + (isAns ? " (IA " + Math.round(ans.p * 100) + " %)" : "");
            b.title = on ? retireTitle : isAns ? "Reponse de l'IA. " + aiDetail(ai, ans) : "C'est " + (AI_LABEL[lab] || lab);
            b.addEventListener("click", function () { onPick(lab, on); });
            row.appendChild(b);
        });
        return row;
    }
    function sendTruth(ep, truth, note) {
        var body = { truth: truth };
        if (note != null) body.note = note;
        else if (truth && ep.ai && ep.ai.note) body.note = ep.ai.note;  // garde le commentaire
        send("POST", API.episodes + "/" + ep.id + "/ai-vote", body).then(function (r) {
            ep.ai = r.ai;
            refreshAi(ep);
            toast("success", truth ? "Avis enregistre, merci" : "Avis retire");
            // Groupe en envoi "sur avis de l'operateur" : la fiche est partie
            if (r.sent && S.openId === ep.id) { toast("info", FD_LABELS[r.sent] || "Envoi : " + r.sent); openDetail(ep.id); }
        }).catch(function (e) { toast("error", e.message); });
    }
    // Reponse sur UNE photo (une photo = une cible signalee par la camera) :
    // memes pilules, classees par l'avis de l'IA sur cette photo. Apres un
    // clic, on passe a la photo suivante sans reponse.
    function photoTruthPicker(g, p, idx) {
        var t = p.truth || {};
        var n = g.photos.filter(function (x) { return x.truth; }).length;
        var wrap = el("div", "dt-ai-vote dt-photo-truth");
        // La question porte sur le cadre ORANGE ; on nomme le cadre IA qui y tombe
        var tgt = targetBox(p);
        var q = el("span", "dt-ai-vote-q");
        if (!p.rect) q.appendChild(document.createTextNode("Pas de cadre de la camera sur cette photo : qu'est-ce qu'on y voit ? " +
            (g.photos.length > 1 ? "(" + n + " / " + g.photos.length + " photos repondues)" : "")));
        else {
            q.appendChild(document.createTextNode("Dans le "));
            q.appendChild(el("b", "dt-q-orange", "cadre orange"));
            q.appendChild(document.createTextNode(" (cible de la camera)" + (tgt ? ", = cadre IA " + tgt.n : "") + ", c'est quoi ? " +
                (g.photos.length > 1 ? "(" + n + " / " + g.photos.length + " photos repondues)" : "")));
        }
        wrap.appendChild(q);
        wrap.appendChild(truthRow(p.ai, p.answer, t.truth, "Retirer ma reponse", function (lab, on) {
            sendPhotoTruth(g, p, idx, on ? null : lab, on ? null : t.note);
        }));
        if (p.verifying) wrap.appendChild(el("div", "dt-ai-vote-by", "L'IA analyse cette photo..."));
        if (t.truth) {
            wrap.appendChild(el("div", "dt-ai-vote-by", "Reponse : " + (TRUTH_NAME[t.truth] || AI_NAME[t.truth] || t.truth) +
                (t.vote ? " - IA " + (t.vote === "up" ? "juste" : "trompee") : "") + (t.by ? ", par " + t.by + " " + ago(t.at) : "")));
            var nr = el("div", "dt-truth-note");
            var inp = document.createElement("input");
            inp.type = "text"; inp.maxLength = 300; inp.placeholder = "Commentaire sur cette photo (facultatif)";
            inp.value = t.note || "";
            var sb = el("button", "dt-btn", "Enregistrer"); sb.type = "button";
            function save() { sendPhotoTruth(g, p, idx, t.truth, inp.value, true); }
            sb.addEventListener("click", save);
            inp.addEventListener("keydown", function (e) { if (e.key === "Enter") save(); });
            nr.appendChild(inp); nr.appendChild(sb);
            wrap.appendChild(nr);
        }
        return wrap;
    }
    function sendPhotoTruth(g, p, idx, truth, note, stay) {
        var body = { photo: p.photo, truth: truth };
        if (note) body.note = note;
        send("POST", API.episodes + "/" + g.ep.id + "/photos/" + idx + "/truth", body).then(function (r) {
            p.truth = r.truth;
            if (r.ai) { g.ep.ai = r.ai; refreshAi(g.ep); }
            var next = -1;
            if (truth && !stay) {
                for (var k = 1; k < g.photos.length; k++) {
                    var j = (idx - k + g.photos.length) % g.photos.length;  // vers les plus anciennes
                    if (!g.photos[j].truth) { next = j; break; }
                }
            }
            if (gallery !== g) return;
            if (next >= 0 && g.idx === idx) g.go(next); else if (g.idx === idx) g.render(); else g.marks();
            toast("success", truth ? (stay ? "Commentaire enregistre" : next >= 0 ? "Reponse enregistree, photo suivante" : "Reponse enregistree, merci") : "Reponse retiree");
        }).catch(function (e) { toast("error", e.message); });
    }
    // Photo jamais vue par l'IA (le recepteur s'arrete a la premiere photo
    // confirmee) : on la lui fait analyser a l'affichage
    function verifyPhoto(g, p, idx) {
        p.verifying = true;
        send("POST", API.episodes + "/" + g.ep.id + "/photos/" + idx + "/verify", { photo: p.photo }).then(function (r) {
            p.ai = r.ai;
            p.answer = r.answer || null;
        }).catch(function () { p.ai_failed = true; }).then(function () {
            p.verifying = false;
            if (gallery === g && g.idx === idx) g.render();
        });
    }
    // Filtree alors que l'avis IA (SigLIP) voit une personne / un vehicule :
    // a verifier, jamais "fausse alerte probable"
    function aiDoubt(ai) {
        if (!ai || ai.status !== "filtered") return null;
        var g = (ai.guess || []).filter(function (x) { return x.label === "personne" || x.label === "vehicule"; })
            .sort(function (a, b) { return b.p - a.p; })[0];
        return g && g.p >= 0.5 ? g : null;
    }

    function card(ep) {
        var k = kind(ep.types);
        var c = el("button", "dt-card" + (ep.status === "new" ? " is-new" : "") + (ep.active ? " is-active" : "") +
            (ep.status === "closed" ? " is-closed" : "") + (ep.id === S.openId ? " is-open" : ""));
        c.type = "button";
        var th = el("div", "dt-thumb");
        if (ep.thumb) {
            var im = document.createElement("img");
            im.loading = "lazy"; im.alt = ""; im.src = ep.thumb;
            im.addEventListener("error", function () { th.textContent = ""; th.appendChild(icon("no_photography")); });
            th.appendChild(im);
        } else th.appendChild(icon("no_photography"));
        if (ep.photos_n > 1) th.appendChild(el("span", "dt-thumb-n", ep.photos_n + " photos"));
        c.appendChild(th);
        var b = el("div", "dt-card-body");
        var top = el("div", "dt-card-top");
        ep.types.forEach(function (t) { var s = TYPE[t] || TYPE.other; top.appendChild(badge(s.cls, s.icon, s.label)); });
        // Hors planning : pas une intrusion au sens propre, ni "En cours" ni "A traiter"
        if (ep.armed === false) { if (ep.status === "closed") top.appendChild(badge("dt-b-closed", null, STATUS.closed)); }
        else if (ep.active) top.appendChild(badge("dt-b-active", "emergency", "En cours"));
        else if (ep.status !== "seen") top.appendChild(badge("dt-b-" + ep.status, null, STATUS[ep.status]));
        if (ep.armed === false) top.appendChild(badge("dt-b-offplan", "schedule", "Hors planning"));
        var ab = aiBadge(ep.ai);
        if (ab) top.appendChild(ab);
        if (ep.motion && ep.motion.state === "immobile") top.appendChild(badge("dt-b-offplan", "local_parking", "A l'arret ?"));
        // Envoyee aux tablettes (intrusion_dispatch)
        if (ep.sent) top.appendChild(badge("dt-b-confirmed", "directions_run", ep.sent === "pc_org" ? "PC Org" : "Patrouille"));
        top.appendChild(el("span", "dt-card-time", fmtTime(ep.started_at)));
        b.appendChild(top);
        b.appendChild(el("div", "dt-card-where", ep.camera_name + (ep.channel_name ? " - " + ep.channel_name : "")));
        var meta = el("div", "dt-card-meta");
        ep.zones.forEach(function (z) { var zc = el("span", "dt-zone-chip"); var i = el("i"); i.style.background = z.color; zc.appendChild(i); zc.appendChild(document.createTextNode(z.name)); meta.appendChild(zc); });
        meta.appendChild(el("span", "", "Duree " + fmtDur(ep.duration_s)));
        if (ep.targets > 1) meta.appendChild(el("span", "", ep.targets + " cibles"));
        meta.appendChild(el("span", "", isToday(ep.started_at) ? ago(ep.started_at) : fmtDay(ep.started_at)));
        b.appendChild(meta);
        c.appendChild(b);
        c.addEventListener("click", function () { openDetail(ep.id); });
        return c;
    }

    function groupOf(ep) {
        if (S.groupBy === "group") {
            var ch = chanByKey(chanKey(ep));
            var gs = S.config.groups.filter(function (g) { return ch && (ch.groups || []).indexOf(g._id) >= 0; });
            return gs.length ? gs.map(function (g) { return { key: g._id, label: g.name, color: gColor(g) }; }) : [{ key: "_", label: "Hors groupe", color: "#94a3b8" }];
        }
        if (S.groupBy === "zone") return ep.zones.length ? ep.zones.map(function (z) { return { key: z.id, label: z.name, color: z.color }; }) : [{ key: "_", label: "Hors zone", color: "#94a3b8" }];
        if (S.groupBy === "camera") return [{ key: chanKey(ep), label: ep.camera_name + (ep.channel_name ? " - " + ep.channel_name : ""), color: "#475569" }];
        if (S.groupBy === "type") { var t = TYPE[kind(ep.types)]; return [{ key: kind(ep.types), label: t.label + "s", color: t.color }]; }
        return [{ key: "", label: "" }];
    }

    function renderList() {
        var l = $("dt-list");
        var keep = l.scrollTop;
        l.textContent = "";
        $("dt-count").textContent = S.items.length + (S.next ? "+" : "") + " intrusion" + (S.items.length > 1 ? "s" : "");
        if (!S.items.length) {
            var em = el("div", "dt-empty");
            em.appendChild(icon("verified_user"));
            em.appendChild(el("div", "", S.status === "new" ? "Aucune intrusion a traiter." : "Aucune intrusion : " + periodText().toLowerCase() + "."));
            if (!S.config.channels.length) em.appendChild(el("div", "dt-help", "Aucune camera n'a l'usage Detection d'intrusion : activez-le sur un canal dans la page Cameras."));
            l.appendChild(em);
            return;
        }
        if (!S.groupBy) {
            var day = "";
            S.items.forEach(function (ep) {
                // Plusieurs jours a la suite (nuit, 24 h, 7 j) : un titre par jour
                if (S.mode !== "day" && dayKey(ep.started_at) !== day) {
                    day = dayKey(ep.started_at);
                    l.appendChild(el("div", "dt-group-title", dayText(day, { weekday: "long", day: "numeric", month: "long" })));
                }
                l.appendChild(card(ep));
            });
        } else {
            var groups = {}, order = [];
            S.items.forEach(function (ep) {
                groupOf(ep).forEach(function (g) {
                    if (!groups[g.key]) { groups[g.key] = { g: g, items: [] }; order.push(g.key); }
                    groups[g.key].items.push(ep);
                });
            });
            order.sort(function (a, b) { return groups[b].items.length - groups[a].items.length; });
            order.forEach(function (k) {
                var g = groups[k];
                var h = el("div", "dt-group-title");
                var i = el("i"); i.style.background = g.g.color; h.appendChild(i);
                h.appendChild(document.createTextNode(g.g.label));
                h.appendChild(el("em", "", String(g.items.length)));
                l.appendChild(h);
                g.items.forEach(function (ep) { l.appendChild(card(ep)); });
            });
        }
        if (S.next) {
            var more = el("div", "dt-more");
            var mb = el("button", "dt-btn", "Afficher plus"); mb.type = "button";
            mb.addEventListener("click", function () { loadList(false); });
            more.appendChild(mb);
            l.appendChild(more);
        }
        l.scrollTop = keep;
    }

    /* ---------------- fiche ---------------- */
    // Etiquette du cadre de la camera : ce que dit la camera ET ce que voit
    // l'IA (son pourcentage le plus haut), cote a cote
    function boxTag(p) {
        var tag = el("span", "dt-box-tag", "camera : " + (BOX_LABEL[p.type] || "objet"));
        var top = aiAnswer(p);
        var tip = "Ce que la camera a cru voir" + (p.target_id ? " (cible " + p.target_id + ")" : "");
        // Etiquette courte (camera seule) : la reponse de l'IA est sous la
        // photo et en infobulle, sinon les etiquettes se chevauchent
        if (p.ai) {
            var lab = ansText(top);
            tip += ". Reponse de l'IA : " + lab + ". " + aiDetail(p.ai, top);
        }
        tag.title = tip + ". Le cadre en pointilles = ce que detecte l'IA.";
        return tag;
    }
    function photoView(p, ep, big) {
        var wrap = el("div", "dt-photo");
        var im = document.createElement("img");
        im.alt = "Photo de l'intrusion";
        im.src = p.photo;
        wrap.appendChild(im);
        if (p.rect) {
            // Cadre fin + etiquette, a la maniere des modeles de detection
            var bx = el("div", "dt-box" + (p.rect.y < 0.06 ? " tag-inside" : ""));
            bx.style.left = (p.rect.x * 100) + "%"; bx.style.top = (p.rect.y * 100) + "%";
            bx.style.width = (p.rect.w * 100) + "%"; bx.style.height = (p.rect.h * 100) + "%";
            bx.style.setProperty("--bc", CIBLE_COLOR);
            bx.appendChild(boxTag(p));
            wrap.appendChild(bx);
        }
        aiBoxes(p).forEach(function (it) {
            wrap.appendChild(aiBoxEl(it, { x: 0, y: 0, w: 1, h: 1 }, p));
        });
        spreadWhenReady(wrap, im);
        ((p.label && p.label.boxes) || []).forEach(function (b) {
            wrap.appendChild(labelBoxEl(b, { x: 0, y: 0, w: 1, h: 1 }, p.label.by));
        });
        wrap.appendChild(el("div", "dt-photo-cap", p.cap ? p.cap : p.snapshot
            ? "Capture Cockpit, " + Math.round(p.snap_delay_s || 0) + " s apres l'alerte (camera sans photo) : la cible a pu bouger"
            : (TYPE[p.type] || TYPE.other).label + " - " + fmtTime(p.at)));
        return wrap;
    }

    // Zone de la photo a afficher pour zoomer sur la cible (fractions de
    // l'image), au format du cadre (ratio largeur / hauteur = frameRatio).
    function zoomRegion(rect, imgRatio, frameRatio) {
        var rw = Math.max(rect.w * 2.6, rect.h * 2.6 * frameRatio / imgRatio, 0.06);
        var rh = rw * imgRatio / frameRatio;
        if (rh > 1) { rh = 1; rw = frameRatio / imgRatio; }
        rw = Math.min(rw, 1);
        var cx = rect.x + rect.w / 2, cy = rect.y + rect.h / 2;
        return {
            x: Math.min(Math.max(0, cx - rw / 2), 1 - rw), y: Math.min(Math.max(0, cy - rh / 2), 1 - rh),
            w: rw, h: rh,
        };
    }

    // Decoupage zoome sur la cible, a partir de la photo de scene (meme
    // fichier, recadre en CSS : pas de requete supplementaire)
    function zoomView(p) {
        var z = el("div", "dt-zoom");
        if (!p.rect) { z.appendChild(icon("crop_free")); return z; }
        var frame = 4 / 3;
        var im = document.createElement("img");
        im.alt = "Zoom sur la cible";
        im.addEventListener("load", function () {
            var r = zoomRegion(p.rect, (im.naturalWidth / im.naturalHeight) || 16 / 9, frame);
            im.style.width = (100 / r.w) + "%";
            im.style.left = (-r.x / r.w * 100) + "%";
            im.style.top = (-r.y / r.h * 100) + "%";
            var bx = el("div", "dt-box");
            bx.style.left = ((p.rect.x - r.x) / r.w * 100) + "%"; bx.style.top = ((p.rect.y - r.y) / r.h * 100) + "%";
            bx.style.width = (p.rect.w / r.w * 100) + "%"; bx.style.height = (p.rect.h / r.h * 100) + "%";
            bx.style.setProperty("--bc", CIBLE_COLOR);
            bx.appendChild(boxTag(p));
            if ((p.rect.y - r.y) / r.h < 0.08) bx.classList.add("tag-inside");
            z.appendChild(bx);
            aiBoxes(p).forEach(function (it) { z.appendChild(aiBoxEl(it, r, p)); });
            ((p.label && p.label.boxes) || []).forEach(function (b) { z.appendChild(labelBoxEl(b, r, p.label.by)); });
            z.appendChild(el("span", "dt-zoom-x", "x" + Math.max(1, Math.round(1 / r.w * 10) / 10)));
            requestAnimationFrame(function () { spreadNums(z); });
        });
        im.src = p.photo;
        z.appendChild(im);
        return z;
    }

    // Galerie d'une intrusion : photo de scene + zoom cible, fleches,
    // compteur, bandeau de vignettes, touches fleches gauche / droite.
    var gallery = null;
    function buildGallery(photos, start, ep) {
        var g = { photos: photos, idx: start, root: el("div", "dt-gallery"), ep: ep || null };
        // Bloc visuel (photo + zoom cote a cote, vignettes) qui reste en haut
        // de la fiche ; les questions defilent dessous sans perdre la photo
        var visual = el("div", "dt-visual"), vrow = el("div", "dt-visual-row");
        var stage = el("div", "dt-stage");
        var side = el("div", "dt-zoom-wrap");
        var answers = el("div", "dt-answers");
        // Questions d'entrainement de l'IA : rangees a part (bloc repliable de la fiche)
        g.train = el("div", "dt-zoom-info");
        var strip = photos.length > 1 ? el("div", "dt-strip") : null;
        function nav(cls, ic, delta, label) {
            var b = el("button", "dt-nav " + cls); b.type = "button"; b.title = label; b.setAttribute("aria-label", label);
            b.appendChild(icon(ic));
            b.addEventListener("click", function (e) { e.stopPropagation(); g.go(g.idx + delta); });
            return b;
        }
        g.render = function () {
            var p = photos[g.idx];
            stage.textContent = "";
            var view = photoView(p);
            view.title = "Agrandir";
            view.addEventListener("click", function () { openLightbox(photos, g.idx, "scene"); });
            stage.appendChild(view);
            if (photos.length > 1) {
                stage.appendChild(nav("prev", "chevron_left", -1, "Photo precedente"));
                stage.appendChild(nav("next", "chevron_right", 1, "Photo suivante"));
                stage.appendChild(el("span", "dt-counter", (g.idx + 1) + " / " + photos.length));
            }
            side.textContent = "";
            var zv = zoomView(p);
            zv.title = "Agrandir le zoom";
            zv.addEventListener("click", function () { openLightbox(photos, g.idx, "zoom"); });
            side.appendChild(zv);
            answers.textContent = "";
            g.train.textContent = "";
            var info = el("div", "dt-zoom-info");
            // Qui dit quoi : la camera (cadre orange) contre l'IA, sur une ligne
            info.appendChild(el("span", "dt-ans-head", fmtTime(p.at) + (p.target_id ? " - cible " + p.target_id : "") +
                " - la camera signale : " + (BOX_LABEL[p.type] || "une cible") + (p.rect ? "" : " (sans cadre)")));
            var pa = p.ai;
            if (pa) {
                // Une seule reponse de l'IA ; le detail des deux modeles en infobulle
                var decided = pa.decision === "confirmed" || (!pa.decision && (pa.real_conf || 0) >= 0.3);
                var top = aiAnswer(p);
                // Personne / vehicule DANS le cadre orange (pas ailleurs sur la photo)
                var onTarget = !!top && !top.hors && (top.label === "personne" || top.label === "vehicule") && (top.src !== "avis" || top.p >= 0.6);
                var pd = onTarget ? null : aiDoubt({ status: "filtered", guess: pa.guess });
                var concl = el("span", "dt-ai-concl " + (onTarget ? "is-real" : pd || decided ? "is-doubt" : "is-false"));
                concl.textContent = "L'IA repond : " + ansText(top) +
                    (onTarget ? (decided ? " - intrusion confirmee" : " - sous le seuil d'alerte")
                        : decided ? " - a verifier : l'alerte est passee pour une personne / un vehicule hors du cadre"
                        : pd ? " - a verifier" : " - fausse alerte probable");
                concl.title = aiDetail(pa, top);
                info.appendChild(concl);
            }
            if (p.label) {
                var nb = { personne: 0, vehicule: 0 };
                p.label.boxes.forEach(function (b) { nb[b.category] = (nb[b.category] || 0) + 1; });
                var parts = [];
                if (nb.personne) parts.push(nb.personne + " personne" + (nb.personne > 1 ? "s" : ""));
                if (nb.vehicule) parts.push(nb.vehicule + " vehicule" + (nb.vehicule > 1 ? "s" : ""));
                info.appendChild(el("span", "dt-label-sum", "Verifie" + (p.label.by ? " par " + p.label.by : "") + " : " +
                    (parts.length ? parts.join(", ") : "rien sur cette photo")));
            }
            if (g.ep) {
                if (!pa && !p.verifying && !p.ai_failed) verifyPhoto(g, p, g.idx);
                g.train.appendChild(photoTruthPicker(g, p, g.idx));
                if (detOthers(p).length) g.train.appendChild(detFeedback(g, p, g.idx));
                var ab = el("button", "dt-btn dt-annot-open"); ab.type = "button";
                ab.appendChild(icon("ads_click"));
                ab.appendChild(document.createTextNode(p.label ? "Corriger les cadres" : "Indiquer personne / vehicule"));
                ab.addEventListener("click", function () {
                    var i = g.idx;
                    openAnnotator(g.ep, i, function () { g.render(); refreshAi(g.ep); });
                });
                g.train.appendChild(ab);
            }
            answers.appendChild(info);
            g.marks();
        };
        // Vignettes : photo courante + photos deja repondues
        g.marks = function () {
            if (strip) Array.prototype.forEach.call(strip.children, function (b, i) {
                b.classList.toggle("is-current", i === g.idx);
                b.classList.toggle("is-answered", !!photos[i].truth);
            });
        };
        g.go = function (i) {
            g.idx = (i + photos.length) % photos.length;
            g.render();
            if (strip && strip.children[g.idx]) strip.children[g.idx].scrollIntoView({ block: "nearest", inline: "nearest" });
        };
        if (photos.length > 1) onSwipe(stage, function (d) { g.go(g.idx + d); });
        vrow.appendChild(stage);
        vrow.appendChild(side);
        visual.appendChild(vrow);
        g.root.appendChild(visual);
        if (strip) {
            photos.forEach(function (p, i) {
                var b = el("button"); b.type = "button"; b.title = fmtTime(p.at);
                var im = document.createElement("img"); im.src = p.thumb; im.alt = ""; im.loading = "lazy";
                b.appendChild(im);
                b.addEventListener("click", function () { g.go(i); });
                strip.appendChild(b);
            });
            visual.appendChild(strip);
        }
        g.root.appendChild(answers);
        g.render();
        return g;
    }

    // Fiche ouverte depuis la galerie : barre "Retour a la galerie / Suivante"
    // et retour a la galerie a la fermeture (back.id = la fiche concernee)
    var back = null;
    function backBar() {
        if (!back) return null;
        var bar = el("div", "dt-backbar");
        var b = el("button", "dt-btn"); b.type = "button";
        b.appendChild(icon("arrow_back")); b.appendChild(document.createTextNode("Retour a la galerie"));
        b.addEventListener("click", function () { closeDetail(); });
        bar.appendChild(b);
        var nx = el("button", "dt-btn dt-btn-primary"); nx.type = "button";
        var has = back.hasNext && back.hasNext();
        nx.disabled = !has;
        nx.title = has ? "Intrusion suivante de la galerie encore sans avis" : "Plus d'intrusion sans avis dans les photos chargees";
        nx.appendChild(document.createTextNode("Suivante")); nx.appendChild(icon("arrow_forward"));
        nx.addEventListener("click", function () { var bk = back; if (bk && bk.onNext) bk.onNext(); });
        bar.appendChild(nx);
        return bar;
    }
    // Intrusion voisine dans la liste (fleches de la fiche)
    function neighbour(n) {
        var i = S.items.map(function (x) { return x.id; }).indexOf(S.openId);
        return i < 0 ? null : S.items[i + n] || null;
    }
    function syncStep() {
        $("dt-ep-prev").disabled = !neighbour(-1); $("dt-ep-next").disabled = !neighbour(1);
    }
    function foldOpen(key) { try { return localStorage.getItem(key) === "1"; } catch (e) { return false; } }
    function fold(title, key, open) {
        var d = el("details", "dt-fold"), sm = el("summary", "", title);
        d.appendChild(sm); d.open = !!open;
        // Seul un clic de l'operateur est retenu (pas une ouverture automatique)
        if (key) sm.addEventListener("click", function () { try { localStorage.setItem(key, d.open ? "0" : "1"); } catch (e) { /* stockage bloque */ } });
        return d;
    }
    var feedAuto = false;
    // syncDay : lien direct (alerte, WhatsApp), le journal se place sur ce jour
    function openDetail(id, syncDay) {
        if (back && back.id !== id) back = null;
        if (feedOff()) { feedAuto = true; setFeed(true); }
        S.openId = id;
        renderList();
        syncStep();
        var box = $("dt-detail"), body = $("dt-detail-body"), foot = $("dt-detail-foot");
        box.hidden = false;
        syncSheet();
        body.textContent = "";
        foot.textContent = "";
        body.appendChild(el("div", "dt-skel"));
        getJSON(API.episodes + "/" + id).then(function (ep) {
            if (S.openId !== id) return;
            // Intrusion deja cloturee ouverte par un lien : la liste doit la montrer
            if (syncDay && ep.status === "closed" && S.status) { S.status = ""; $("dt-status").value = ""; updateFilterCount(); refreshAll(); }
            if (syncDay && !isToday(ep.started_at)) {
                setMode("day"); S.date = dayKey(ep.started_at);
                if (ep.armed === false) { S.planning = "all"; $("dt-planning").value = "all"; updateFilterCount(); }
                renderNav(); refreshAll();
            }
            body.textContent = "";
            var bb = backBar();
            if (bb) body.appendChild(bb);
            var title = $("dt-detail-title");
            title.textContent = "";
            ep.types.forEach(function (t) { var s = TYPE[t] || TYPE.other; title.appendChild(badge(s.cls, s.icon, s.label)); });
            title.appendChild(document.createTextNode(" " + ep.camera_name));

            gallery = null;
            if (ep.photos.length) {
                // Galerie : derniere photo affichee d'abord (la plus recente)
                gallery = buildGallery(ep.photos, ep.photos.length - 1, ep);
                body.appendChild(gallery.root);
            } else {
                body.appendChild(el("p", "dt-help", "Pas de photo : activez l'envoi de l'image dans les reglages de la detection sur la camera."));
            }

            var facts = el("div", "dt-facts");
            [[fmtTime(ep.started_at), (isToday(ep.started_at) ? "aujourd'hui" : fmtDay(ep.started_at))],
             [fmtDur(ep.duration_s), ep.active ? "en cours" : "duree"],
             [String(ep.targets || 1), "cible" + (ep.targets > 1 ? "s" : "") + " detectee" + (ep.targets > 1 ? "s" : "")]].forEach(function (f) {
                var d = el("div", "dt-fact"); d.appendChild(el("b", "", f[0])); d.appendChild(el("span", "", f[1])); facts.appendChild(d);
            });
            var where = el("div");
            where.appendChild(el("h4", "dt-sec", "Ou"));
            where.appendChild(el("div", "", ep.camera_name + (ep.channel_name ? " - " + ep.channel_name : "") + " (canal " + ep.channel + ")"));
            var zr = el("div", "dt-card-meta");
            ep.zones.forEach(function (z) { var zc = el("span", "dt-zone-chip"); var i = el("i"); i.style.background = z.color; zc.appendChild(i); zc.appendChild(document.createTextNode(z.name)); zr.appendChild(zc); });
            if (ep.regions.length) zr.appendChild(el("span", "", "Zone camera " + ep.regions.join(", ")));
            where.appendChild(zr);
            if (ep.target_pos) where.appendChild(el("div", "dt-help", "Cible estimee (point rouge sur la carte) : a " + ep.target_pos.dist_m +
                " m de la camera, a " + ep.target_pos.err_m + " m pres"));
            where.appendChild(el("div", "dt-help", ep.armed === false ? "Hors planning : aucune alerte envoyee"
                : ep.ai && ep.ai.status === "filtered" ? "Filtree par l'IA : aucune alerte envoyee" : "Dans le planning : alerte envoyee"));
            body.appendChild(where);
            body.appendChild(facts);
            body.appendChild(fieldDispatchPanel(ep));
            if (ep.vlm || ep.photos.some(function (p) { return p.rect; })) body.appendChild(vlmPanel(ep));
            if (ep.motion) body.appendChild(motionPanel(ep));
            // Avis et entrainement de l'IA : replies, sauf si l'IA hesite ou si
            // l'operateur vient de la galerie d'entrainement
            if (ep.ai || gallery) {
                var tr = fold("C'est quoi ? Repondre et entrainer l'IA", "dt-fold-ia", back || aiDoubt(ep.ai) || foldOpen("dt-fold-ia"));
                if (gallery) tr.appendChild(gallery.train);
                if (ep.ai) tr.appendChild(aiPanel(ep));
                body.appendChild(tr);
            }

            if (ep.messages && ep.messages.length) {
                var tl = fold("Messages de la camera (" + ep.messages.length + ")", "dt-fold-msg", foldOpen("dt-fold-msg"));
                var list = el("div", "dt-timeline");
                ep.messages.forEach(function (m) {
                    var r = el("div");
                    r.appendChild(el("time", "", fmtTime(m.at)));
                    r.appendChild(el("span", "", (TYPE[m.target] || TYPE.other).label + (m.region != null ? " - zone " + m.region : "") + (m.target_id ? " - cible " + m.target_id : "")));
                    list.appendChild(r);
                });
                tl.appendChild(list);
                body.appendChild(tl);
            }

            // Traitement
            var st = el("div", "dt-help");
            st.textContent = "Statut : " + STATUS[ep.status] + (ep.status_by ? " par " + ep.status_by + " " + ago(ep.status_at) : "");
            foot.appendChild(st);
            var note = document.createElement("textarea");
            note.className = "dt-note"; note.placeholder = "Note (facultative)"; note.value = ep.note || "";
            foot.appendChild(note);
            var acts = el("div", "dt-actions");
            [["seen", "visibility", "Marquer vue"], ["closed", "task_alt", "Cloturer"], ["new", "undo", "Remettre a traiter"]].forEach(function (a) {
                if (a[0] === ep.status) return;
                var b = el("button", "dt-btn" + (a[0] === "closed" ? " dt-btn-primary" : "")); b.type = "button";
                b.appendChild(icon(a[1])); b.appendChild(document.createTextNode(a[2]));
                b.addEventListener("click", function () {
                    send("POST", API.status, { ids: [ep.id], status: a[0], note: note.value }).then(function () {
                        toast("success", "Intrusion " + STATUS[a[0]].toLowerCase());
                        refreshAll();
                        // Cloturee : le traitement est fini, on ferme le volet
                        if (a[0] === "closed") closeDetail(); else openDetail(ep.id);
                    }).catch(function (e) { toast("error", e.message); });
                });
                acts.appendChild(b);
            });
            foot.appendChild(acts);
            // Centrer la carte sur la camera, ou sur la cible si le canal est cale
            var ch = chanByKey(chanKey(ep));
            S.openCam = ep.camera_id; drawCams();  // camera de la fiche reperee sur la carte
            if (!layers.target) layers.target = L.layerGroup().addTo(map);
            layers.target.clearLayers();
            var tp = ep.target_pos;
            if (tp) {
                if (ch && ch.map) L.polyline([[ch.map.lat, ch.map.lng], [tp.lat, tp.lng]], { color: "#dc2626", weight: 2, dashArray: "5 5", interactive: false }).addTo(layers.target);
                L.circle([tp.lat, tp.lng], { radius: tp.err_m, color: "#dc2626", weight: 1, fillOpacity: 0.12, interactive: false }).addTo(layers.target);
                L.circleMarker([tp.lat, tp.lng], { radius: 7, color: "#fff", weight: 2, fillColor: "#dc2626", fillOpacity: 1 })
                    .bindTooltip("Cible estimee : a " + tp.dist_m + " m de la camera (+/- " + tp.err_m + " m)").addTo(layers.target);
                map.panTo([tp.lat, tp.lng]);
            } else if (ch && ch.map) map.panTo([ch.map.lat, ch.map.lng]);
        }).catch(function (e) {
            body.textContent = "";
            body.appendChild(el("p", "dt-help", "Fiche indisponible (" + e.message + ")."));
        });
    }
    function closeDetail(stay) {
        var bk = back;
        back = null;
        $("dt-detail").hidden = true; S.openId = null; S.openCam = null; gallery = null; syncSheet(); renderList(); drawCams();
        if (feedAuto) { feedAuto = false; setFeed(false); }
        if (layers.target) layers.target.clearLayers();
        if (bk && !stay && bk.onBack) bk.onBack();
    }
    function closeLightbox() { $("dt-lightbox").hidden = true; syncSheet(); }

    // Visionneuse plein ecran : scene ou zoom, navigation entre les photos
    var lb = null;
    function openLightbox(photos, idx, mode) {
        lb = { photos: photos, idx: idx, mode: mode || "scene" };
        renderLightbox();
        $("dt-lightbox").hidden = false;
        syncSheet();
    }
    function renderLightbox() {
        var f = $("dt-lightbox-frame");
        f.textContent = "";
        var p = lb.photos[lb.idx];
        var v = lb.mode === "zoom" ? zoomView(p) : photoView(p);
        v.classList.add(lb.mode === "zoom" ? "dt-zoom-big" : "dt-photo-big");
        v.addEventListener("click", function (e) { e.stopPropagation(); });
        f.appendChild(v);
        var bar = el("div", "dt-lb-bar");
        bar.addEventListener("click", function (e) { e.stopPropagation(); });
        if (lb.photos.length > 1) {
            var pv = el("button", "", ""); pv.type = "button"; pv.appendChild(icon("chevron_left")); pv.title = "Photo precedente (fleche gauche)";
            pv.addEventListener("click", function () { lbGo(-1); });
            bar.appendChild(pv);
            bar.appendChild(el("span", "", (lb.idx + 1) + " / " + lb.photos.length));
            var nx = el("button", "", ""); nx.type = "button"; nx.appendChild(icon("chevron_right")); nx.title = "Photo suivante (fleche droite)";
            nx.addEventListener("click", function () { lbGo(1); });
            bar.appendChild(nx);
        }
        [["scene", "image", "Scene"], ["zoom", "zoom_in", "Zoom cible"]].forEach(function (m) {
            var b = el("button", lb.mode === m[0] ? "is-on" : ""); b.type = "button";
            b.appendChild(icon(m[1])); b.appendChild(document.createTextNode(m[2]));
            b.title = "Touche Z : basculer scene / zoom";
            b.addEventListener("click", function () { lb.mode = m[0]; renderLightbox(); });
            bar.appendChild(b);
        });
        f.appendChild(bar);
    }
    function lbGo(delta) {
        lb.idx = (lb.idx + delta + lb.photos.length) % lb.photos.length;
        renderLightbox();
        if (gallery && gallery.photos === lb.photos) gallery.go(lb.idx);
    }

    /* ---------------- configuration de la carte ---------------- */
    function setEdit(on) {
        S.edit = on;
        $("dt-edit-btn").classList.toggle("active", on);
        if (on && isPhone()) setView("map");
        if (on) { closeDetail(true); renderConfig(); } else { S.placing = null; hint(""); endDrawing(); setEditZone(null); }
        $("dt-config").hidden = !on;
        syncSheet();
        if (map) setTimeout(function () { map.invalidateSize(); }, 80);
        redrawMap();
    }
    function redrawMap() { drawCams(); drawZones(); }

    function hint(text) {
        var h = document.querySelector(".dt-map-hint");
        if (!h) { h = el("div", "dt-map-hint"); document.querySelector(".dt-map-area").appendChild(h); }
        h.textContent = text || "";
        h.hidden = !text;
    }

    // Trois onglets : groupes et horaires, cameras, zones. Le formulaire d'une
    // zone prend toute la place du volet.
    function renderConfig() {
        var body = $("dt-config-body"), top = body.scrollTop;
        body.textContent = "";
        Array.prototype.forEach.call(document.querySelectorAll("#dt-cfg-tabs button"), function (b) { b.classList.toggle("active", b.dataset.cfg === S.cfgTab); });
        if (S.editZone) { body.appendChild(zoneForm(S.editZone)); body.scrollTop = 0; return; }
        if (S.cfgTab === "groups") configGroups(body);
        else if (S.cfgTab === "cams") configCams(body);
        else configZones(body);
        body.scrollTop = top;
    }
    function setCfgTab(t) {
        S.cfgTab = t; S.placing = null; hint("");
        setEditZone(null);
        renderConfig();
        $("dt-config-body").scrollTop = 0;
        redrawMap();
    }
    function cfgButton(ic, text, cb, cls) {
        var b = el("button", "dt-btn" + (cls ? " " + cls : "")); b.type = "button";
        b.appendChild(icon(ic)); b.appendChild(document.createTextNode(text));
        b.addEventListener("click", cb);
        return b;
    }
    function swatch(color) { var s = el("span", "dt-swatch"); s.style.background = color; return s; }

    function configGroups(body) {
        body.appendChild(el("p", "dt-help", "Un groupe dit QUAND ses cameras declenchent une alerte (ex. la nuit). En dehors, les detections sont gardees dans le journal (hors planning), sans alerte. Une camera sans groupe est active en permanence."));
        S.config.groups.forEach(function (g) {
            var it = el("div", "dt-cfg-item");
            it.appendChild(swatch(gColor(g)));
            var gr = el("div", "grow");
            gr.appendChild(el("b", "", g.name));
            gr.appendChild(el("span", "sub", g.members.length + " canal(aux) - " + g.state_label));
            it.appendChild(gr);
            it.appendChild(stateChip(g));
            var b = el("button", "dt-btn", "Modifier"); b.type = "button";
            b.addEventListener("click", function () { openGroupForm(g); });
            it.appendChild(b);
            body.appendChild(it);
        });
        body.appendChild(cfgButton("group_add", "Nouveau groupe", function () { openGroupForm(newGroupDraft()); }, "dt-self"));
    }

    function searchBox(placeholder, value, cb) {
        var i = document.createElement("input");
        i.type = "search"; i.className = "dt-search"; i.placeholder = placeholder; i.value = value || ""; i.setAttribute("aria-label", placeholder);
        i.addEventListener("input", function () { cb(i.value); });
        return i;
    }
    function norm(t) { return (t || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }

    function configCams(body) {
        var devs = devices(), miss = devs.filter(function (d) { return !d.map; }).length;
        if (!devs.length) { body.appendChild(el("p", "dt-help", "Aucun canal n'a l'usage Detection d'intrusion. Activez-le dans la page Cameras.")); return; }
        var list = el("div", "dt-cfg-list");
        function fill() {
            list.textContent = "";
            var q = norm(S.cfgQ);
            var shown = devs.filter(function (d) {
                return (!S.cfgNoPos || !d.map) && (!q || norm(d.name + " " + d.channels.map(function (c) { return c.channel_name; }).join(" ") + " " +
                    groupsOfDevice(d).map(function (g) { return g.name; }).join(" ")).indexOf(q) >= 0);
            });
            shown.forEach(function (d) { list.appendChild(camRow(d, fill)); });
            if (!shown.length) list.appendChild(el("p", "dt-help", "Aucune camera ne correspond."));
        }
        body.appendChild(searchBox("Chercher parmi " + devs.length + " cameras (nom ou groupe)", S.cfgQ, function (v) { S.cfgQ = v; fill(); }));
        if (miss || S.cfgNoPos) {
            var l = el("label", "dt-link-row"), cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = S.cfgNoPos;
            cb.addEventListener("change", function () { S.cfgNoPos = cb.checked; fill(); });
            l.appendChild(cb); l.appendChild(el("span", "", "Seulement les " + miss + " cameras absentes de la carte"));
            body.appendChild(l);
        }
        body.appendChild(el("p", "dt-help", "Cliquez une camera pour ses actions. Dans cet onglet, une camera se deplace aussi en la glissant sur la carte (confirmation demandee)."));
        body.appendChild(list);
        fill();
    }
    function camRow(ch, refill) {
        var open = S.cfgOpen === ch.id, gs = groupsOfDevice(ch), mine = zonesOfDevice(ch);
        var it = el("div", "dt-cam-row" + (open ? " is-open" : "") + (S.placing === ch.id ? " is-placing" : ""));
        var h = el("button", "dt-cam-head"); h.type = "button"; h.setAttribute("aria-expanded", open ? "true" : "false");
        h.appendChild(swatch(gs.length ? gColor(gs[0]) : "#94a3b8"));
        h.appendChild(el("b", "", ch.name));
        h.appendChild(el("span", "sub", gs.map(function (g) { return g.name; }).join(", ") || "sans groupe"));
        if (!ch.map) { var no = icon("location_off"); no.title = "Absente de la carte"; h.appendChild(no); }
        h.appendChild(icon(open ? "expand_less" : "expand_more"));
        h.addEventListener("click", function () {
            S.cfgOpen = open ? null : ch.id;
            if (!open && ch.map) map.panTo([ch.map.lat, ch.map.lng]);
            refill();
        });
        it.appendChild(h);
        if (!open) return it;
        var nc = ch.channels.filter(function (x) { return x.calibrated; }).length;
        var d = el("div", "dt-cam-more");
        d.appendChild(el("span", "sub", (ch.channels.length > 1 ? ch.channels.length + " canaux : " : "Canal : ") + ch.channels.map(function (x) { return x.channel_name; }).join(", ")));
        d.appendChild(el("span", "sub", ch.map_source === "geo" ? "Position : couche GPS des cameras (" + (ch.geo_name || "par IP") + ")"
            : ch.map_source === "manual" ? "Position : placee a la main" : "Aucune position (absente de la couche GPS)"));
        if (mine.length) d.appendChild(el("span", "sub", "Zone(s) : " + mine.map(function (z) { return z.name; }).join(", ")));
        if (nc) d.appendChild(el("span", "sub", "Cibles placees par calage : " + nc + "/" + ch.channels.length + " canal(aux)"));
        var acts = el("div", "dt-actions");
        acts.appendChild(cfgButton("location_on", S.placing === ch.id ? "Cliquez la carte" : ch.map ? "Deplacer" : "Placer", function () { startPlacing(ch); }, ch.map ? "" : "dt-btn-primary"));
        // Zones de detection de cette IP : un ou plusieurs polygones
        acts.appendChild(cfgButton("draw", "Dessiner une zone", function () {
            startDrawing({ _id: "", name: ch.name + " - zone " + (mine.length + 1), color: "#d97706", notes: "",
                links: ch.channels.map(function (x) { return { camera_id: x.camera_id, channel: x.channel, regions: [] }; }) });
        }));
        // Calage image -> sol : position estimee des cibles (detection_calib)
        if (ch.map) acts.appendChild(cfgButton("pin_drop", nc ? "Calage photo (" + nc + "/" + ch.channels.length + ")" : "Caler la photo", function () {
            openCalib(ch, nc === ch.channels.length ? 0 : Math.max(0, ch.channels.findIndex(function (x) { return !x.calibrated; })));
        }));
        // Intrusion de TEST sur le mur TV (/intrusions-mur) : ni alerte,
        // ni liste, ni compteurs ; derniere photo reelle de la camera
        acts.appendChild(cfgButton("connected_tv", "Tester sur le mur TV", function () {
            send("POST", "/api/detection/test-mur", { camera_id: ch.id }).then(function (r) {
                toast("success", "Intrusion de test sur le mur TV pendant " + r.duree_s + " s" +
                    (r.photo ? " (derniere photo de la camera)" : " (pas encore de photo pour cette camera)"));
            }).catch(function (e) { toast("error", e.message); });
        }));
        // Sur place, devant la camera : position GPS du telephone
        if (navigator.geolocation && window.isSecureContext) acts.appendChild(cfgButton("my_location", "A ma position", function () {
            toast("info", "Localisation en cours...");
            navigator.geolocation.getCurrentPosition(function (pos) {
                var acc = Math.round(pos.coords.accuracy);
                if (acc > 50) toast("warning", "Precision faible (" + acc + " m) : ajustez ensuite en faisant glisser la camera");
                savePosition(ch, pos.coords.latitude, pos.coords.longitude);
                map.setView([pos.coords.latitude, pos.coords.longitude], 19);
            }, function (err) {
                toast("error", "Position indisponible : " + (err.code === 1 ? "autorisation refusee" : err.message));
            }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
        }));
        if (ch.map_source === "manual") acts.appendChild(cfgButton("undo", "Oublier la position manuelle", function () { savePosition(ch, null, null); }));
        d.appendChild(acts);
        it.appendChild(d);
        return it;
    }

    function configZones(body) {
        body.appendChild(el("p", "dt-help", "Facultatif : un perimetre dessine sur la carte et lie a des cameras, pour filtrer les intrusions et les alertes. Les horaires, eux, se reglent par groupe."));
        body.appendChild(cfgButton("draw", "Dessiner une zone", function () { startDrawing(null); }, "dt-btn-primary dt-self"));
        S.config.zones.forEach(function (z) {
            var it = el("div", "dt-cfg-item");
            it.appendChild(swatch(z.color));
            var g = el("div", "grow");
            g.appendChild(el("b", "", z.name));
            g.appendChild(el("span", "sub", z.links.length + " canal(aux) lie(s)"));
            it.appendChild(g);
            var b = el("button", "dt-btn", "Modifier"); b.type = "button";
            b.addEventListener("click", function () {
                openZoneForm(z);
                if (z.polygon && z.polygon.length) map.fitBounds(L.latLngBounds(z.polygon).pad(0.4), { maxZoom: 19, paddingTopLeft: isPhone() ? [0, 0] : [470, 0] });
            });
            it.appendChild(b);
            body.appendChild(it);
        });
    }

    /* ---------------- Calage image -> sol (detection_calib.py) ----------------
       Reperes AU SOL cliques sur une photo du canal puis au meme endroit sur
       la carte (4 au moins, 5 ou plus pour mesurer l'erreur). La hauteur,
       l'inclinaison et l'objectif de la camera sont contenus dans le calage :
       rien a saisir. Le point au sol d'une cible = milieu du bas de son cadre. */
    var CAL = null;
    function calProject(fit, u, v) {
        if (!fit || !fit.H) return null;
        var H = fit.H, w = H[2][0] * u + H[2][1] * v + H[2][2];
        if (!w || (w > 0) !== ((fit.w_sign || 1) > 0)) return null;
        var x = (H[0][0] * u + H[0][1] * v + H[0][2]) / w, y = (H[1][0] * u + H[1][1] * v + H[1][2]) / w;
        var d = Math.sqrt(x * x + y * y);
        if (d > (CAL && CAL.maxDist || 500)) return null;
        var k = 111320 * Math.cos(fit.origin.lat * Math.PI / 180);
        return { lat: fit.origin.lat + y / 111320, lng: fit.origin.lng + x / k, dist: Math.round(d) };
    }
    function openCalib(dv, idx) {
        var ch = dv.channels[idx || 0];
        send("GET", "/api/detection/calib/" + ch.camera_id + "/" + ch.channel).then(function (r) {
            var c = r.calib || {};
            CAL = { dv: dv, idx: idx || 0, ch: ch, camera: r.camera, photos: r.photos || [], recent: r.recent || [],
                    maxDist: r.max_dist_m, points: (c.points || []).map(function (p) { return { img: p.img, map: p.map }; }),
                    photo: c.photo || (r.photos[0] && r.photos[0].rel) || null, fit: c.H ? c : null, saved: !!c.H,
                    pending: null, test: null, dirty: false };
            buildCalib();
        }).catch(function (e) { toast("error", e.message); });
    }
    function buildCalib() {
        var old = $("dt-cal"); if (old) { if (CAL.mapObj) CAL.mapObj.remove(); old.remove(); }
        var dlg = el("dialog", "dt-cal"); dlg.id = "dt-cal";
        var head = el("div", "dt-cal-head");
        head.appendChild(el("b", "", "Position des cibles : " + CAL.dv.name));
        if (CAL.dv.channels.length > 1) {
            var sel = document.createElement("select");
            CAL.dv.channels.forEach(function (x, i) { var o = new Option(x.channel_name, String(i)); o.selected = i === CAL.idx; sel.appendChild(o); });
            sel.addEventListener("change", function () { closeCalib(); openCalib(CAL_DV, +sel.value); });
            var CAL_DV = CAL.dv;
            head.appendChild(sel);
        } else head.appendChild(el("span", "dt-help", CAL.ch.channel_name));
        var x = el("button", "dt-icon-btn"); x.type = "button"; x.title = "Fermer"; x.appendChild(icon("close"));
        x.addEventListener("click", closeCalib);
        head.appendChild(x);
        dlg.appendChild(head);
        dlg.appendChild(el("p", "dt-help", "Cliquez un repere AU SOL sur la photo (pied de poteau, angle bas d'un batiment, marquage, bord de route), puis le meme endroit sur la carte. " +
            "4 reperes au moins, 5 ou plus pour mesurer l'erreur, repartis du premier plan au fond et de gauche a droite. " +
            "Jamais le haut d'un poteau ni un toit : la hauteur de la camera est deduite des reperes au sol."));
        if (CAL.photos.length > 1) {
            var strip = el("div", "dt-cal-strip");
            CAL.photos.forEach(function (p) {
                var t = el("button", "dt-cal-thumb" + (p.rel === CAL.photo ? " is-on" : "")); t.type = "button";
                t.title = p.at ? "Photo du " + fmtDay(p.at) + " " + fmtTime(p.at) : "Photo du calage";
                var im = document.createElement("img"); im.src = p.url; im.alt = ""; t.appendChild(im);
                t.addEventListener("click", function () { CAL.photo = p.rel; buildCalib(); });
                strip.appendChild(t);
            });
            dlg.appendChild(strip);
        }
        var grid = el("div", "dt-cal-grid");
        var pic = el("div", "dt-cal-img");
        var ph = CAL.photos.filter(function (p) { return p.rel === CAL.photo; })[0];
        if (ph) {
            var img = document.createElement("img"); img.src = ph.url; img.alt = "Photo du canal"; img.draggable = false;
            pic.appendChild(img);
            pic.addEventListener("click", function (e) {
                var r = img.getBoundingClientRect();
                var u = (e.clientX - r.left) / r.width, v = (e.clientY - r.top) / r.height;
                if (u < 0 || u > 1 || v < 0 || v > 1) return;
                calImageClick({ x: Math.round(u * 10000) / 10000, y: Math.round(v * 10000) / 10000 });
            });
        } else pic.appendChild(el("p", "dt-help", "Aucune photo de ce canal pour l'instant : le calage se fait sur une photo d'intrusion."));
        grid.appendChild(pic);
        var mdiv = el("div", "dt-cal-map");
        grid.appendChild(mdiv);
        dlg.appendChild(grid);
        var status = el("div", "dt-cal-status"); status.id = "dt-cal-status";
        dlg.appendChild(status);
        var list = el("ol", "dt-cal-list"); list.id = "dt-cal-list";
        dlg.appendChild(list);
        var foot = el("div", "dt-actions");
        var tb = el("button", "dt-btn", "Tester un point"); tb.type = "button"; tb.id = "dt-cal-test";
        tb.title = "Puis cliquez la photo : le point s'affiche sur la carte avec sa distance";
        tb.addEventListener("click", function () { CAL.testing = !CAL.testing; CAL.pending = null; calRender(); });
        foot.appendChild(tb);
        if (CAL.saved) {
            var del = el("button", "dt-btn", "Effacer le calage"); del.type = "button";
            del.addEventListener("click", function () {
                send("DELETE", "/api/detection/calib/" + CAL.ch.camera_id + "/" + CAL.ch.channel).then(function () {
                    toast("success", "Calage efface : les fiches gardent la position de la camera");
                    closeCalib(); loadConfig().then(function () { if (S.edit) renderConfig(); });
                }).catch(function (e) { toast("error", e.message); });
            });
            foot.appendChild(del);
        }
        var sp = el("span"); sp.style.flex = "1"; foot.appendChild(sp);
        var save = el("button", "dt-btn dt-btn-primary", "Enregistrer"); save.type = "button"; save.id = "dt-cal-save";
        save.addEventListener("click", function () { calFit(true); });
        foot.appendChild(save);
        dlg.appendChild(foot);
        document.body.appendChild(dlg);
        dlg.addEventListener("close", function () { if (CAL && CAL.mapObj) { CAL.mapObj.remove(); CAL.mapObj = null; } dlg.remove(); });
        dlg.showModal();
        var center = CAL.camera ? [CAL.camera.lat, CAL.camera.lng] : CENTER;
        var m = L.map(mdiv, { center: center, zoom: 19, maxZoom: 22 });
        L.tileLayer("https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/jpeg&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}",
            { attribution: "IGN-F/Geoplateforme", maxNativeZoom: 19, maxZoom: 22 }).addTo(m);
        CAL.mapObj = m;
        CAL.mapLayer = L.layerGroup().addTo(m);
        m.on("click", function (e) { calMapClick({ lat: e.latlng.lat, lng: e.latlng.lng }); });
        setTimeout(function () { m.invalidateSize(); if (CAL.points.length) m.fitBounds(L.latLngBounds(CAL.points.map(function (p) { return [p.map.lat, p.map.lng]; }).concat([center])).pad(0.2), { maxZoom: 20 }); }, 60);
        calRender();
    }
    function closeCalib() { var d = $("dt-cal"); if (d) d.close(); }
    function calImageClick(pt) {
        if (CAL.testing) { CAL.test = { img: pt, pos: calProject(CAL.fit, pt.x, pt.y) }; calRender(); return; }
        if (CAL.points.length >= 12) { toast("warning", "12 reperes au plus"); return; }
        if (CAL.pending && CAL.pending.map) { CAL.points.push({ img: pt, map: CAL.pending.map }); CAL.pending = null; calChanged(); }
        else { CAL.pending = { img: pt }; calRender(); }
    }
    function calMapClick(ll) {
        if (CAL.testing) return;
        if (CAL.points.length >= 12) { toast("warning", "12 reperes au plus"); return; }
        if (CAL.pending && CAL.pending.img) { CAL.points.push({ img: CAL.pending.img, map: ll }); CAL.pending = null; calChanged(); }
        else { CAL.pending = { map: ll }; calRender(); }
    }
    function calChanged() {
        CAL.dirty = true;
        if (CAL.points.length >= 4) calFit(false); else { CAL.fit = null; calRender(); }
    }
    function calFit(save) {
        if (CAL.points.length < 4) { toast("warning", "4 reperes au moins"); return; }
        send("POST", "/api/detection/calib/" + CAL.ch.camera_id + "/" + CAL.ch.channel,
             { points: CAL.points, photo: CAL.photo, save: !!save }).then(function (r) {
            CAL.fit = r;
            CAL.fitError = null;
            if (save) {
                CAL.saved = true; CAL.dirty = false;
                toast("success", "Calage enregistre : les prochaines fiches d'intrusion de ce canal auront la position estimee de la cible");
                loadConfig().then(function () { if (S.edit) renderConfig(); });
            }
            calRender();
        }).catch(function (e) { CAL.fit = null; CAL.fitError = e.message; calRender(); if (save) toast("error", e.message); });
    }
    function calRender() {
        if (!CAL || !$("dt-cal")) return;
        var pic = document.querySelector("#dt-cal .dt-cal-img");
        Array.prototype.forEach.call(pic.querySelectorAll(".dt-cal-pin, .dt-cal-dot"), function (n) { n.remove(); });
        function pin(pt, txt, cls) {
            var p = el("span", cls || "dt-cal-pin", txt);
            p.style.left = (pt.x * 100) + "%"; p.style.top = (pt.y * 100) + "%";
            pic.appendChild(p);
        }
        var errs = (CAL.fit && CAL.fit.errors) || [];
        CAL.points.forEach(function (p, i) { pin(p.img, String(i + 1), "dt-cal-pin" + (errs[i] > 5 ? " is-bad" : "")); });
        if (CAL.pending && CAL.pending.img) pin(CAL.pending.img, "?", "dt-cal-pin is-pending");
        if (CAL.test) pin(CAL.test.img, "", "dt-cal-dot");
        var lg = CAL.mapLayer;
        lg.clearLayers();
        if (CAL.camera) L.circleMarker([CAL.camera.lat, CAL.camera.lng], { radius: 7, color: "#fff", weight: 2, fillColor: "#2563eb", fillOpacity: 1 })
            .bindTooltip("Camera").addTo(lg);
        CAL.points.forEach(function (p, i) {
            var mk = L.marker([p.map.lat, p.map.lng], { draggable: true, icon: L.divIcon({ className: "dt-cal-mapnum" + (errs[i] > 5 ? " is-bad" : ""),
                html: "<span>" + (i + 1) + "</span>", iconSize: [24, 24], iconAnchor: [12, 12] }) }).addTo(lg);
            mk.on("dragend", function (e) { var ll = e.target.getLatLng(); p.map = { lat: ll.lat, lng: ll.lng }; calChanged(); });
        });
        if (CAL.pending && CAL.pending.map) L.circleMarker([CAL.pending.map.lat, CAL.pending.map.lng], { radius: 9, color: "#f59e0b", weight: 3, fillOpacity: 0 }).addTo(lg);
        // Controle : points au sol des dernieres intrusions du canal (doivent tomber la ou passent les gens)
        if (CAL.fit && CAL.fit.H) {
            CAL.recent.forEach(function (r) {
                var pos = calProject(CAL.fit, r.u, r.v);
                if (pos) L.circleMarker([pos.lat, pos.lng], { radius: 4, color: "#b45309", weight: 1, fillColor: "#f59e0b", fillOpacity: 0.8, interactive: false }).addTo(lg);
            });
        }
        if (CAL.test && CAL.test.pos) {
            L.circleMarker([CAL.test.pos.lat, CAL.test.pos.lng], { radius: 8, color: "#fff", weight: 2, fillColor: "#dc2626", fillOpacity: 1 })
                .bindTooltip("A " + CAL.test.pos.dist + " m de la camera", { permanent: true }).addTo(lg);
        }
        var st = $("dt-cal-status");
        var n = CAL.points.length;
        st.className = "dt-cal-status" + (CAL.fitError ? " is-bad" : "");
        st.textContent = CAL.testing ? (CAL.fit ? "Test : cliquez la photo, le point rouge montre ou il tombe sur la carte" + (CAL.test && !CAL.test.pos ? " (au-dessus de l'horizon ou trop loin)" : "") : "Test impossible : calez d'abord 4 reperes")
            : CAL.fitError ? CAL.fitError
            : CAL.pending ? (CAL.pending.img ? "Repere " + (n + 1) + " : cliquez maintenant le meme endroit sur la carte" : "Repere " + (n + 1) + " : cliquez maintenant le meme endroit sur la photo")
            : n < 4 ? n + " repere(s) sur 4 minimum"
            : CAL.fit && CAL.fit.err_m != null ? "Erreur moyenne aux reperes : " + CAL.fit.err_m + " m (chaque repere controle sans lui-meme). Points orange : dernieres intrusions du canal."
            : "Cale avec 4 reperes : ajoutez-en un 5e pour mesurer l'erreur. Points orange : dernieres intrusions du canal.";
        var tb = $("dt-cal-test"); if (tb) tb.classList.toggle("dt-btn-primary", !!CAL.testing);
        var sv = $("dt-cal-save"); if (sv) sv.disabled = n < 4 || !CAL.fit;
        var list = $("dt-cal-list");
        list.textContent = "";
        CAL.points.forEach(function (p, i) {
            var li = el("li", errs[i] > 5 ? "is-bad" : "");
            li.appendChild(el("span", "", "Repere " + (i + 1) + (errs[i] != null ? " : ecart " + errs[i] + " m" + (errs[i] > 5 ? " (a verifier : bien au sol, meme endroit ?)" : "") : "")));
            var rm = el("button", "dt-link-btn", "Retirer"); rm.type = "button";
            rm.addEventListener("click", function () { CAL.points.splice(i, 1); calChanged(); });
            li.appendChild(rm);
            list.appendChild(li);
        });
    }

    function startPlacing(dv) {
        endDrawing();
        S.placing = dv.id;
        hint("Cliquez sur la carte a l'emplacement de " + dv.name + (dv.channels.length > 1 ? " (ses " + dv.channels.length + " canaux)" : ""));
        renderConfig();
        redrawMap();
    }
    function stopPlacing() { S.placing = null; hint(""); redrawMap(); }

    function savePosition(dv, lat, lng) {
        send("PUT", API.cameras + dv.id + "/position", lat == null ? {} : { lat: lat, lng: lng }).then(function () {
            toast("success", lat == null ? "Position manuelle oubliee" : "Position enregistree");
            return loadConfig();
        }).catch(function (e) { toast("error", e.message); });
    }

    /* Trace d'une zone : volet efface, barre sur la carte, clics reserves au
       trace (cameras et zones existantes ne reagissent plus). Terminer =
       bouton, double-clic, Entree ou clic sur le premier point. */
    function startDrawing(zone) {
        S.placing = null; hint("");
        setEditZone(null);
        S.cfgTab = "zones";
        S.drawing = { zone: zone ? JSON.parse(JSON.stringify(zone)) : null, points: [], cursor: null };
        $("dt-config").hidden = true;
        document.body.classList.add("dt-drawing");
        map.doubleClickZoom.disable();
        syncSheet();
        redrawMap();
        renderDrawing();
    }
    function renderDrawing() {
        layers.draw.clearLayers();
        var bar = $("dt-drawbar");
        bar.hidden = !S.drawing;
        bar.textContent = "";
        if (!S.drawing) return;
        var pts = S.drawing.points, n = pts.length;
        bar.appendChild(el("span", "dt-drawbar-t", n === 0 ? "Cliquez sur la carte le premier point du contour" + (S.drawing.zone && S.drawing.zone.name ? " (" + S.drawing.zone.name + ")" : "")
            : n < 3 ? n + " point" + (n > 1 ? "s" : "") + ", encore " + (3 - n) + " au moins" : n + " points : Terminer, ou double-clic"));
        var undo = cfgButton("undo", "Dernier point", undoPoint); undo.disabled = !n; bar.appendChild(undo);
        bar.appendChild(cfgButton("close", "Abandonner", abandonDrawing));
        var fin = cfgButton("check", "Terminer", finishDrawing, "dt-btn-primary"); fin.disabled = n < 3; bar.appendChild(fin);
        if (n > 1) L.polyline(pts, { color: "#f59e0b", weight: 3, interactive: false }).addTo(layers.draw);
        pts.forEach(function (p, i) {
            var first = i === 0 && n >= 3;
            var m = L.circleMarker(p, { radius: first ? 9 : 5, color: "#fff", weight: 2, fillColor: "#f59e0b", fillOpacity: 1, interactive: first });
            if (first) m.on("click", function (e) { L.DomEvent.stopPropagation(e); finishDrawing(); });
            m.addTo(layers.draw);
        });
        S.drawing.guide = L.polyline([], { color: "#f59e0b", weight: 2, dashArray: "6 5", interactive: false }).addTo(layers.draw);
        renderGuide();
    }
    // Trait vers la souris, et fermeture du contour
    function renderGuide() {
        var d = S.drawing;
        if (!d || !d.guide || !d.points.length) return;
        var line = [d.points[d.points.length - 1]];
        if (d.cursor) line.push(d.cursor);
        if (d.points.length > 1) line.push(d.points[0]);
        d.guide.setLatLngs(line);
    }
    function undoPoint() { if (S.drawing && S.drawing.points.length) { S.drawing.points.pop(); renderDrawing(); } }
    function endDrawing() {
        if (!S.drawing) return;
        S.drawing = null;
        document.body.classList.remove("dt-drawing");
        map.doubleClickZoom.enable();
        $("dt-config").hidden = !S.edit;
        syncSheet();
        renderDrawing();
    }
    function abandonDrawing() {
        var z = S.drawing && S.drawing.zone;
        endDrawing();
        // Contour refait puis abandonne : on retrouve la zone telle qu'elle etait
        setEditZone(z && z.polygon ? z : null);
        renderConfig();
        redrawMap();
    }
    function inPolygon(pt, poly) {
        var c = false;
        for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
            if ((poly[i][0] > pt.lat) !== (poly[j][0] > pt.lat) &&
                pt.lng < (poly[j][1] - poly[i][1]) * (pt.lat - poly[i][0]) / (poly[j][0] - poly[i][0]) + poly[i][1]) c = !c;
        }
        return c;
    }
    function finishDrawing() {
        if (!S.drawing) return;
        if (S.drawing.points.length < 3) { toast("warning", "Au moins 3 points"); return; }
        var z = S.drawing.zone || { _id: "", name: "", color: "#d97706", links: [], notes: "" };
        z.polygon = S.drawing.points.map(function (p) { return [p.lat, p.lng]; });
        endDrawing();
        // Nouvelle zone : les cameras situees dans le contour sont proposees
        if (!z._id && !(z.links || []).length) {
            z.links = S.config.channels.filter(function (c) { return c.map && inPolygon(c.map, z.polygon); })
                .map(function (c) { return { camera_id: c.camera_id, channel: c.channel, regions: [] }; });
        }
        setEditZone(z);
        renderConfig();
        redrawMap();
        var n = document.querySelector("#dt-config-body .dt-zone-form input"); if (n && !isPhone()) n.focus();
    }
    // Zone en cours de modification : contour dans layers.draw, sommets deplacables
    function setEditZone(z) {
        S.editZone = z;
        layers.draw.clearLayers();
        if (!z || !z.polygon || z.polygon.length < 3) return;
        var poly = L.polygon(z.polygon, { color: z.color, weight: 3, dashArray: "6 4", fillColor: z.color, fillOpacity: 0.2, interactive: false }).addTo(layers.draw);
        S.editShape = poly;
        z.polygon.forEach(function (p, i) {
            var m = L.marker(p, { draggable: true, zIndexOffset: 900, icon: L.divIcon({ className: "dt-vertex", iconSize: [14, 14], iconAnchor: [7, 7] }) });
            m.bindTooltip("Glisser pour ajuster", { className: "dt-tip", direction: "top", offset: [0, -6] });
            m.on("drag", function () { var q = m.getLatLng(); z.polygon[i] = [q.lat, q.lng]; poly.setLatLngs(z.polygon); });
            m.addTo(layers.draw);
        });
    }

    /* ---------------- groupe et planning (fenetre dediee) ---------------- */
    // Planning = semaines types (7 jours x 96 quarts d'heure), exceptions
    // datees ou liees aux epreuves, regle des jours feries ; priorite :
    // forcage > exception > ferie > semaine type (detection_arming.py).
    var WEEK_COLORS = ["#2563eb", "#7c3aed", "#0d9488", "#db2777", "#ca8a04", "#4b5563"];
    var EMPTY_DAY = new Array(97).join("0");
    var FULL_DAY = new Array(97).join("1");
    var DAY_FULL = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];
    var plan = null;  // {g, a, week, tab, month}

    function dayString(fromH, toH) {
        var s = "";
        for (var q = 0; q < 96; q++) s += (q >= fromH * 4 && q < toH * 4) ? "1" : "0";
        return s;
    }
    function orStr(a, b) { var s = ""; for (var i = 0; i < 96; i++) s += (a[i] === "1" || b[i] === "1") ? "1" : "0"; return s; }
    var WEEK_PRESETS = [
        ["Toutes les nuits 22h - 6h", function () { var d = orStr(dayString(0, 6), dayString(22, 24)); return [d, d, d, d, d, d, d]; }],
        ["Hors heures de bureau", function () { var d = orStr(dayString(0, 7), dayString(19, 24)); return [d, d, d, d, d, FULL_DAY, FULL_DAY]; }],
        ["Week-end entier", function () { return [EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, FULL_DAY, FULL_DAY]; }],
        ["Tout actif", function () { return [FULL_DAY, FULL_DAY, FULL_DAY, FULL_DAY, FULL_DAY, FULL_DAY, FULL_DAY]; }],
        ["Tout effacer", function () { return [EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY, EMPTY_DAY]; }],
    ];

    function newGroupDraft() {
        var d = orStr(dayString(0, 6), dayString(22, 24));
        var used = S.config.groups.map(function (g) { return gColor(g); });
        return { _id: "", name: "", color: PALETTE.filter(function (c) { return used.indexOf(c) < 0; })[0] || PALETTE[0], members: [],
            arming: { mode: "schedule", weeks: [{ id: "w1", name: "Semaine normale", grid: [d, d, d, d, d, d, d] }],
                default_week: "w1", exceptions: [], holidays: "normal", override: null } };
    }
    function weekColor(id) {
        var i = plan.a.weeks.map(function (w) { return w.id; }).indexOf(id);
        return WEEK_COLORS[(i < 0 ? 0 : i) % WEEK_COLORS.length];
    }
    function currentWeek() { return plan.a.weeks.filter(function (w) { return w.id === plan.week; })[0] || plan.a.weeks[0]; }
    function planDirty() { $("dt-plan-msg").textContent = "Modifications non enregistrees"; }

    function openGroupForm(g) { openPlan(g); }
    function openPlan(g) {
        var copy = JSON.parse(JSON.stringify(g));
        var a = copy.arming || {};
        if (!a.weeks || !a.weeks.length) a = newGroupDraft().arming;
        a.exceptions = a.exceptions || [];
        a.holidays = a.holidays || "normal";
        copy.arming = a;
        var today = new Date().toLocaleDateString("fr-CA", { timeZone: TZ }).slice(0, 7);
        plan = { g: copy, a: a, week: a.default_week || a.weeks[0].id, tab: "weeks", month: today };
        $("dt-plan-title").textContent = copy._id ? copy.name : "Nouveau groupe";
        $("dt-plan-state").textContent = "";
        if (copy._id) $("dt-plan-state").appendChild(stateChip(g));
        $("dt-plan-delete").hidden = !copy._id;
        $("dt-plan-msg").textContent = "";
        renderPlanSide();
        setPlanTab("weeks");
        var dlg = $("dt-plan");
        if (!dlg.open) dlg.showModal();
    }

    function setPlanTab(t) {
        plan.tab = t;
        Array.prototype.forEach.call(document.querySelectorAll("#dt-plan-tabs button"), function (b) { b.classList.toggle("active", b.dataset.tab === t); });
        var pane = $("dt-plan-pane");
        pane.textContent = "";
        if (t === "weeks") renderWeeks(pane);
        else if (t === "exceptions") renderExceptions(pane);
        else renderCalendar(pane);
    }

    /* Colonne de gauche : identite, cameras, mode, forcage */
    function renderPlanSide() {
        var side = $("dt-plan-side"), g = plan.g, a = plan.a;
        side.textContent = "";
        var l1 = el("label", "dt-field", "Nom du groupe");
        var n = document.createElement("input"); n.type = "text"; n.value = g.name; n.maxLength = 60; n.placeholder = "Ex. Portes enceinte";
        n.addEventListener("input", function () { g.name = n.value; planDirty(); });
        l1.appendChild(n); side.appendChild(l1);
        var l2 = el("label", "dt-field dt-field-inline", "Couleur");
        var c = document.createElement("input"); c.type = "color"; c.value = g.color || "#2563eb";
        c.addEventListener("input", function () { g.color = c.value; planDirty(); });
        l2.appendChild(c); side.appendChild(l2);

        side.appendChild(el("div", "dt-sec", "Cameras du groupe"));
        var keys = (g.members || []).map(function (m) { return m.key || (m.camera_id + ":" + m.channel); });
        if (!S.config.channels.length) side.appendChild(el("p", "dt-help", "Aucune camera en detection : activez l'usage Detection d'intrusion sur un canal (page Cameras)."));
        // Cameras du groupe d'abord, puis les autres ; recherche au-dela de 12
        var camBox = el("div", "dt-plan-cams");
        if (S.config.channels.length > 12) side.appendChild(searchBox("Chercher une camera", "", function (v) {
            Array.prototype.forEach.call(camBox.children, function (r) { r.hidden = norm(r.textContent).indexOf(norm(v)) < 0; });
        }));
        side.appendChild(camBox);
        S.config.channels.slice().sort(function (a, b) { return (keys.indexOf(b.key) >= 0) - (keys.indexOf(a.key) >= 0); }).forEach(function (ch) {
            var r = el("label", "dt-link-row");
            var cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = keys.indexOf(ch.key) >= 0;
            cb.addEventListener("change", function () {
                g.members = (g.members || []).filter(function (m) { return (m.key || (m.camera_id + ":" + m.channel)) !== ch.key; });
                if (cb.checked) g.members.push({ camera_id: ch.camera_id, channel: ch.channel, key: ch.key });
                planDirty();
            });
            r.appendChild(cb); r.appendChild(el("span", "", ch.camera_name + " - " + ch.channel_name));
            camBox.appendChild(r);
        });

        side.appendChild(el("div", "dt-sec", "Mode"));
        var modes = el("div", "dt-mode dt-mode-col");
        [["schedule", "Selon le planning", "semaines types et exceptions ci-contre"], ["always", "Tout le temps", "alerte permanente"], ["off", "En pause", "aucune alerte, detections gardees hors planning"]].forEach(function (m) {
            var l = el("label"); var r = document.createElement("input");
            r.type = "radio"; r.name = "dt-plan-mode"; r.value = m[0]; r.checked = a.mode === m[0];
            r.addEventListener("change", function () { a.mode = m[0]; planDirty(); if (plan.tab === "calendar") setPlanTab("calendar"); });
            l.appendChild(r); l.appendChild(document.createTextNode(m[1])); l.appendChild(el("em", "", m[2]));
            modes.appendChild(l);
        });
        side.appendChild(modes);

        renderFieldDispatch(side, g);

        side.appendChild(el("div", "dt-sec", "Priorites"));
        side.appendChild(el("p", "dt-help", "1. Forcage temporaire  2. Exception datee (la premiere de la liste)  3. Jour ferie  4. Semaine type par defaut."));

        if (g._id) {
            side.appendChild(el("div", "dt-sec", "Exception immediate (forcage)"));
            var ov = el("div", "dt-override");
            var dur = document.createElement("select");
            [["1", "1 h"], ["4", "4 h"], ["12", "12 h"], ["24", "24 h"], ["72", "3 jours"]].forEach(function (o) { dur.appendChild(new Option(o[1], o[0])); });
            function doForce(state) {
                send("POST", API.groups + "/" + g._id + "/override", { state: state, hours: +dur.value }).then(function (r) {
                    toast("success", r.state_label);
                    $("dt-plan-state").textContent = ""; $("dt-plan-state").appendChild(stateChip(r));
                    loadConfig();
                }).catch(function (e) { toast("error", e.message); });
            }
            var on = el("button", "dt-btn", "Activer"); on.type = "button"; on.addEventListener("click", function () { doForce("on"); });
            var off = el("button", "dt-btn", "Desactiver"); off.type = "button"; off.addEventListener("click", function () { doForce("off"); });
            ov.appendChild(on); ov.appendChild(off); ov.appendChild(el("span", "dt-help", "pendant")); ov.appendChild(dur);
            var cancel = el("button", "dt-link-btn", "Revenir au planning"); cancel.type = "button";
            cancel.addEventListener("click", function () { doForce(null); });
            ov.appendChild(cancel);
            side.appendChild(ov);
        }
    }

    /* Envoi des intrusions aux tablettes Field (intrusion_dispatch.py) :
       mode, cibles, anti-rafale, plafond horaire */
    var FD_DEFAULTS = { mode: "off", labels: ["personne"], burst_min: 10, max_per_hour: 6, category: "PCO.Securite" };
    function renderFieldDispatch(side, g) {
        var fd = g.field_dispatch = Object.assign({}, FD_DEFAULTS, g.field_dispatch || {});
        fd.labels = (fd.labels || ["personne"]).slice();
        side.appendChild(el("div", "dt-sec", "Envoi aux tablettes"));
        var modes = el("div", "dt-mode dt-mode-col");
        [["off", "Non", "les intrusions restent sur cette page"],
         ["operator", "Sur avis de l'operateur", "envoi quand vous dites \"personne\" ou \"vehicule\""],
         ["ai", "Automatique", "des que l'IA confirme"]].forEach(function (m) {
            var l = el("label"); var r = document.createElement("input");
            r.type = "radio"; r.name = "dt-plan-fd"; r.value = m[0]; r.checked = fd.mode === m[0];
            r.addEventListener("change", function () { fd.mode = m[0]; planDirty(); opts.hidden = fd.mode === "off"; });
            l.appendChild(r); l.appendChild(document.createTextNode(m[1])); l.appendChild(el("em", "", m[2]));
            modes.appendChild(l);
        });
        side.appendChild(modes);
        var opts = el("div", "dt-fd-opts");
        opts.hidden = fd.mode === "off";
        var labs = el("div", "dt-fd-row");
        labs.appendChild(el("span", "dt-help", "Cibles :"));
        [["personne", "Personne"], ["vehicule", "Vehicule"]].forEach(function (x) {
            var l = el("label", "dt-link-row"); var cb = document.createElement("input");
            cb.type = "checkbox"; cb.checked = fd.labels.indexOf(x[0]) >= 0;
            cb.addEventListener("change", function () {
                fd.labels = fd.labels.filter(function (v) { return v !== x[0]; });
                if (cb.checked) fd.labels.push(x[0]);
                if (!fd.labels.length) { fd.labels = ["personne"]; toast("info", "Au moins une cible : personne gardee"); renderPlanSide(); }
                planDirty();
            });
            l.appendChild(cb); l.appendChild(el("span", "", x[1])); labs.appendChild(l);
        });
        opts.appendChild(labs);
        function num(label, key, min, max, help) {
            var l = el("label", "dt-field dt-field-inline", label);
            var i = document.createElement("input"); i.type = "number"; i.min = min; i.max = max; i.value = fd[key];
            i.style.width = "70px";
            i.addEventListener("change", function () { fd[key] = Math.max(min, Math.min(max, Number(i.value) || 0)); i.value = fd[key]; planDirty(); });
            l.appendChild(i); opts.appendChild(l);
            opts.appendChild(el("p", "dt-help", help));
        }
        num("Anti-rafale (min)", "burst_min", 0, 120, "Une camera deja envoyee depuis moins de ce delai ne relance pas d'envoi : la nouvelle intrusion s'ajoute a la fiche en cours.");
        num("Envois max par heure", "max_per_hour", 1, 60, "Au-dela, la fiche est creee pour le PC Org seulement, sans proposition aux tablettes.");
        opts.appendChild(el("p", "dt-help", "Fiche Securite a la position de la camera, photo jointe, proposee 60 s a la tablette Securite la plus proche (zone de competence couvrant la camera), puis a la suivante, puis file du service."));
        side.appendChild(opts);
    }

    /* Onglet Semaines types : grille a peindre */
    function renderWeeks(pane) {
        var a = plan.a;
        var bar = el("div", "dt-weeks-bar");
        a.weeks.forEach(function (w) {
            var b = el("button", "dt-week-chip" + (w.id === plan.week ? " is-on" : "")); b.type = "button";
            var sw = el("i"); sw.style.background = weekColor(w.id); b.appendChild(sw);
            b.appendChild(document.createTextNode(w.name));
            if (w.id === a.default_week) { var st = icon("star"); st.title = "Semaine par defaut"; b.appendChild(st); }
            b.addEventListener("click", function () { plan.week = w.id; setPlanTab("weeks"); });
            bar.appendChild(b);
        });
        var add = el("button", "dt-week-chip dt-week-add"); add.type = "button";
        add.appendChild(icon("add")); add.appendChild(document.createTextNode("Nouvelle semaine type"));
        add.title = "Copie de la semaine affichee (ex. semaine d'epreuve, fermeture estivale)";
        add.addEventListener("click", function () {
            if (a.weeks.length >= 10) { toast("warning", "10 semaines types au maximum"); return; }
            var cur = currentWeek(), id = "w" + Date.now().toString(36);
            a.weeks.push({ id: id, name: "Semaine " + (a.weeks.length + 1), grid: cur.grid.slice() });
            plan.week = id; planDirty(); setPlanTab("weeks");
        });
        bar.appendChild(add);
        pane.appendChild(bar);

        var w = currentWeek();
        var tools = el("div", "dt-week-tools");
        var nm = document.createElement("input"); nm.type = "text"; nm.value = w.name; nm.maxLength = 40; nm.title = "Nom de la semaine type";
        nm.addEventListener("input", function () { w.name = nm.value || "Semaine"; planDirty(); });
        nm.addEventListener("change", function () { setPlanTab("weeks"); });
        tools.appendChild(nm);
        if (w.id !== a.default_week) {
            var def = el("button", "dt-link-btn", "Definir par defaut"); def.type = "button";
            def.addEventListener("click", function () { a.default_week = w.id; planDirty(); setPlanTab("weeks"); });
            tools.appendChild(def);
            var del = el("button", "dt-link-btn dt-danger-link", "Supprimer"); del.type = "button";
            del.addEventListener("click", function () {
                if (a.exceptions.some(function (x) { return x.action === "week" && x.week_id === w.id; })) {
                    toast("warning", "Semaine utilisee par une exception : modifiez l'exception d'abord"); return;
                }
                a.weeks = a.weeks.filter(function (x) { return x.id !== w.id; });
                plan.week = a.default_week; planDirty(); setPlanTab("weeks");
            });
            tools.appendChild(del);
        } else {
            tools.appendChild(el("span", "dt-help", "Semaine appliquee par defaut, hors exceptions"));
        }
        pane.appendChild(tools);

        var pre = el("div", "dt-presets");
        pre.appendChild(el("span", "", "Remplir :"));
        WEEK_PRESETS.forEach(function (p) {
            var b = el("button", "dt-preset", p[0]); b.type = "button";
            b.addEventListener("click", function () { w.grid = p[1](); planDirty(); setPlanTab("weeks"); });
            pre.appendChild(b);
        });
        var cp = document.createElement("select"); cp.className = "dt-copy-day";
        cp.appendChild(new Option("Copier un jour...", ""));
        DAY_FULL.forEach(function (d, i) {
            cp.appendChild(new Option("Copier " + d.toLowerCase() + " sur les jours ouvres", i + ":wk"));
            cp.appendChild(new Option("Copier " + d.toLowerCase() + " sur toute la semaine", i + ":all"));
        });
        cp.addEventListener("change", function () {
            if (!cp.value) return;
            var p = cp.value.split(":"), src = w.grid[+p[0]];
            for (var i = 0; i < 7; i++) if (p[1] === "all" || i < 5) w.grid[i] = src;
            planDirty(); setPlanTab("weeks");
        });
        pre.appendChild(cp);
        pane.appendChild(pre);
        pane.appendChild(hoursForm(w));
        pane.appendChild(gridEditor(w));
        var lg = el("div", "dt-legend dt-grid-legend");
        var on = el("span"), oi = el("i"); oi.style.background = weekColor(w.id); on.appendChild(oi);
        on.appendChild(document.createTextNode("Actif : detection en marche (photos, intrusions, alertes)"));
        var off = el("span"), fi = el("i"); fi.style.background = "#e2e8f0"; fi.style.border = "1px solid #cbd5e1"; off.appendChild(fi);
        off.appendChild(document.createTextNode("Inactif : tout est ignore"));
        lg.appendChild(on); lg.appendChild(off);
        pane.appendChild(lg);
        pane.appendChild(el("p", "dt-help", "Cliquez-glissez pour peindre les plages actives (au quart d'heure), sur une ou plusieurs lignes. Commencer sur une case active efface. Minuit est entre la fin d'une ligne et le debut de la suivante."));
        pane.appendChild(weekSummary(w));
    }

    // Saisie d'horaires : "de 22:00 a 06:00 tous les jours" (passage de minuit
    // = fin de la plage sur le jour suivant, comme dans la grille).
    function hoursForm(w) {
        var f = el("div", "dt-hours");
        f.appendChild(el("span", "dt-hours-lbl", "Actif de"));
        var t1 = document.createElement("input"); t1.type = "time"; t1.step = 900; t1.value = "22:00";
        var t2 = document.createElement("input"); t2.type = "time"; t2.step = 900; t2.value = "06:00";
        f.appendChild(t1); f.appendChild(el("span", "", "a")); f.appendChild(t2);
        var days = document.createElement("select");
        [["all", "tous les jours"], ["wk", "du lundi au vendredi"], ["we", "samedi et dimanche"]].forEach(function (o) { days.appendChild(new Option(o[1], o[0])); });
        DAY_FULL.forEach(function (d, i) { days.appendChild(new Option("le " + d.toLowerCase(), String(i))); });
        f.appendChild(days);
        function q(v) { var p = (v || "").split(":"); return p.length < 2 ? null : Math.floor((+p[0] * 60 + +p[1]) / 15); }
        function apply(replace) {
            var a = q(t1.value), b = q(t2.value);
            if (a === null || b === null) { toast("warning", "Saisissez les deux heures"); return; }
            if (b === 0) b = 96;  // "a 00:00" = jusqu'a minuit
            if (a === b) { toast("warning", "Heure de debut et de fin identiques : utilisez le modele Tout actif"); return; }
            var sel = days.value === "all" ? [0, 1, 2, 3, 4, 5, 6] : days.value === "wk" ? [0, 1, 2, 3, 4] : days.value === "we" ? [5, 6] : [+days.value];
            var g = w.grid.map(function (s) { return s.split(""); });
            if (replace) sel.forEach(function (d) { for (var i = 0; i < 96; i++) g[d][i] = "0"; });
            sel.forEach(function (d) {
                if (a < b) { for (var i = a; i < b; i++) g[d][i] = "1"; }
                else {  // passe minuit : fin sur le jour suivant
                    for (var j = a; j < 96; j++) g[d][j] = "1";
                    for (var k = 0; k < b; k++) g[(d + 1) % 7][k] = "1";
                }
            });
            w.grid = g.map(function (r) { return r.join(""); });
            planDirty(); setPlanTab("weeks");
        }
        var rep = el("button", "dt-btn dt-btn-primary", "Remplacer"); rep.type = "button";
        rep.title = "Efface les jours choisis puis applique ces horaires";
        rep.addEventListener("click", function () { apply(true); });
        var add = el("button", "dt-btn", "Ajouter"); add.type = "button";
        add.title = "Ajoute cette plage aux horaires deja actifs";
        add.addEventListener("click", function () { apply(false); });
        f.appendChild(rep); f.appendChild(add);
        return f;
    }

    function gridEditor(w) {
        var color = weekColor(w.id);
        var wrap = el("div", "dt-grid");
        wrap.style.setProperty("--wc", color);
        var head = el("div", "dt-grid-row dt-grid-head");
        head.appendChild(el("span", "dt-grid-day", ""));
        var hours = el("div", "dt-grid-hours");
        for (var h = 0; h < 24; h++) hours.appendChild(el("span", "", (h < 10 ? "0" : "") + h));
        head.appendChild(hours);
        wrap.appendChild(head);
        var painting = null;  // {value, rows:{}}
        var cellsByRow = [];
        DAY_FULL.forEach(function (dn, d) {
            var row = el("div", "dt-grid-row");
            row.appendChild(el("span", "dt-grid-day", dn.slice(0, 3)));
            var cells = el("div", "dt-grid-cells");
            cellsByRow[d] = [];
            for (var q = 0; q < 96; q++) {
                var c = el("i", w.grid[d][q] === "1" ? "on" : "");
                if (q % 4 === 0) c.classList.add("hh");
                c.dataset.d = d; c.dataset.q = q;
                cells.appendChild(c);
                cellsByRow[d].push(c);
            }
            row.appendChild(cells);
            wrap.appendChild(row);
        });
        var start = null;
        function apply(target) {
            // Rectangle entre la case de depart et la case courante
            var d0 = Math.min(start.d, target.d), d1 = Math.max(start.d, target.d);
            var q0 = Math.min(start.q, target.q), q1 = Math.max(start.q, target.q);
            for (var d = 0; d < 7; d++) {
                var row = w.grid[d].split("");
                for (var q = 0; q < 96; q++) {
                    var inRect = d >= d0 && d <= d1 && q >= q0 && q <= q1;
                    var v = inRect ? painting.value : painting.base[d][q];
                    row[q] = v;
                    cellsByRow[d][q].classList.toggle("on", v === "1");
                }
                w.grid[d] = row.join("");
            }
        }
        function cellAt(e) {
            var t = document.elementFromPoint(e.clientX, e.clientY);
            return t && t.dataset && t.dataset.q !== undefined ? { d: +t.dataset.d, q: +t.dataset.q } : null;
        }
        wrap.addEventListener("pointerdown", function (e) {
            var c = cellAt(e);
            if (!c) return;
            e.preventDefault();
            start = c;
            painting = { value: w.grid[c.d][c.q] === "1" ? "0" : "1", base: w.grid.slice() };
            apply(c);
            wrap.setPointerCapture(e.pointerId);
        });
        wrap.addEventListener("pointermove", function (e) {
            if (!painting) return;
            var c = cellAt(e);
            if (c) apply(c);
        });
        function end() {
            if (!painting) return;
            painting = null; start = null; planDirty();
            var s = wrap.parentNode && wrap.parentNode.querySelector(".dt-summary");
            if (s) s.replaceWith(weekSummary(w));
        }
        wrap.addEventListener("pointerup", end);
        wrap.addEventListener("pointercancel", end);
        return wrap;
    }

    function spansOf(dayStr) {
        var out = [], s = null;
        for (var q = 0; q <= 96; q++) {
            var on = q < 96 && dayStr[q] === "1";
            if (on && s === null) s = q;
            if (!on && s !== null) { out.push(fmtQ(s) + "-" + fmtQ(q)); s = null; }
        }
        return out;
    }
    function fmtQ(q) { var m = q * 15; return (m === 1440 ? "24" : ("0" + Math.floor(m / 60)).slice(-2)) + ":" + ("0" + (m % 60)).slice(-2); }
    function weekSummary(w) {
        var box = el("div", "dt-summary");
        var total = w.grid.join("").split("1").length - 1;
        box.appendChild(el("b", "", w.name + " : " + Math.round(total / 4) + " h actives par semaine"));
        w.grid.forEach(function (d, i) {
            var sp = spansOf(d);
            box.appendChild(el("div", "", DAY_FULL[i] + " : " + (sp.length ? sp.join(", ") : "inactif")));
        });
        return box;
    }

    /* Onglet Exceptions */
    function renderExceptions(pane) {
        var a = plan.a;
        pane.appendChild(el("p", "dt-help", "Une exception remplace la semaine type sur une periode. La premiere de la liste qui couvre un jour l'emporte (fleches pour changer l'ordre)."));
        var list = el("div", "dt-exc-list");
        if (!a.exceptions.length) list.appendChild(el("div", "dt-empty-small", "Aucune exception."));
        a.exceptions.forEach(function (x, i) { list.appendChild(exceptionRow(x, i)); });
        pane.appendChild(list);
        var adds = el("div", "dt-actions");
        var ad = el("button", "dt-btn"); ad.type = "button"; ad.appendChild(icon("date_range")); ad.appendChild(document.createTextNode("Exception par dates"));
        ad.addEventListener("click", function () {
            var t = new Date().toLocaleDateString("fr-CA", { timeZone: TZ });
            a.exceptions.push({ id: "x" + Date.now().toString(36), label: "Nouvelle exception", kind: "dates", start: t, end: t, yearly: false, action: "on" });
            planDirty(); setPlanTab("exceptions");
        });
        var ae = el("button", "dt-btn"); ae.type = "button"; ae.appendChild(icon("sports_motorsports")); ae.appendChild(document.createTextNode("Exception liee a une epreuve"));
        ae.disabled = !(S.config.events || []).length;
        ae.title = ae.disabled ? "Aucune epreuve dans le parametrage" : "Suit automatiquement les dates de l'epreuve, chaque annee";
        ae.addEventListener("click", function () {
            a.exceptions.push({ id: "x" + Date.now().toString(36), label: "Pendant l'epreuve", kind: "event", event: (S.config.events || [])[0], span: "window", action: a.weeks.length > 1 ? "week" : "on", week_id: a.weeks[a.weeks.length - 1].id });
            planDirty(); setPlanTab("exceptions");
        });
        adds.appendChild(ad); adds.appendChild(ae);
        pane.appendChild(adds);

        pane.appendChild(el("div", "dt-sec", "Jours feries"));
        var hs = document.createElement("select"); hs.className = "dt-select";
        [["normal", "Rien de special (semaine type)"], ["sunday", "Comme un dimanche"], ["on", "Toujours actif"], ["off", "En pause"]].forEach(function (o) { hs.appendChild(new Option(o[1], o[0])); });
        hs.value = a.holidays;
        hs.addEventListener("change", function () { a.holidays = hs.value; planDirty(); });
        pane.appendChild(hs);
        pane.appendChild(el("p", "dt-help", "Jours feries francais calcules automatiquement (Paques, Ascension, Pentecote compris)."));
    }

    function exceptionRow(x, i) {
        var a = plan.a;
        var r = el("div", "dt-exc");
        var top = el("div", "dt-exc-top");
        var lb = document.createElement("input"); lb.type = "text"; lb.value = x.label; lb.maxLength = 60; lb.placeholder = "Libelle";
        lb.addEventListener("input", function () { x.label = lb.value; planDirty(); });
        top.appendChild(lb);
        var up = el("button", "dt-icon-btn"); up.type = "button"; up.title = "Plus prioritaire"; up.appendChild(icon("arrow_upward")); up.disabled = i === 0;
        up.addEventListener("click", function () { a.exceptions.splice(i - 1, 0, a.exceptions.splice(i, 1)[0]); planDirty(); setPlanTab("exceptions"); });
        var dn = el("button", "dt-icon-btn"); dn.type = "button"; dn.title = "Moins prioritaire"; dn.appendChild(icon("arrow_downward")); dn.disabled = i === a.exceptions.length - 1;
        dn.addEventListener("click", function () { a.exceptions.splice(i + 1, 0, a.exceptions.splice(i, 1)[0]); planDirty(); setPlanTab("exceptions"); });
        var rm = el("button", "dt-icon-btn"); rm.type = "button"; rm.title = "Supprimer"; rm.appendChild(icon("delete"));
        rm.addEventListener("click", function () { a.exceptions.splice(i, 1); planDirty(); setPlanTab("exceptions"); });
        top.appendChild(up); top.appendChild(dn); top.appendChild(rm);
        r.appendChild(top);

        var when = el("div", "dt-exc-when");
        if (x.kind === "event") {
            when.appendChild(el("span", "", "Pendant"));
            var es = document.createElement("select");
            (S.config.events || []).forEach(function (e) { es.appendChild(new Option(e, e)); });
            if (x.event && (S.config.events || []).indexOf(x.event) < 0) es.appendChild(new Option(x.event + " (introuvable)", x.event));
            es.value = x.event;
            es.addEventListener("change", function () { x.event = es.value; planDirty(); });
            when.appendChild(es);
            var sp = document.createElement("select");
            sp.appendChild(new Option("du montage au demontage", "window"));
            sp.appendChild(new Option("les jours publics", "public"));
            sp.value = x.span || "window";
            sp.addEventListener("change", function () { x.span = sp.value; planDirty(); });
            when.appendChild(sp);
            when.appendChild(el("span", "dt-help", "chaque annee, selon le parametrage"));
        } else {
            when.appendChild(el("span", "", "Du"));
            var d1 = document.createElement("input"); d1.type = "date"; d1.value = x.start;
            d1.addEventListener("change", function () { x.start = d1.value; if (!x.end || x.end < x.start) { x.end = x.start; d2.value = x.end; } planDirty(); });
            var d2 = document.createElement("input"); d2.type = "date"; d2.value = x.end;
            d2.addEventListener("change", function () { x.end = d2.value; planDirty(); });
            when.appendChild(d1); when.appendChild(el("span", "", "au")); when.appendChild(d2);
            var yl = el("label", "dt-link-row"); var yc = document.createElement("input"); yc.type = "checkbox"; yc.checked = !!x.yearly;
            yc.addEventListener("change", function () { x.yearly = yc.checked; planDirty(); });
            yl.appendChild(yc); yl.appendChild(el("span", "", "chaque annee"));
            when.appendChild(yl);
        }
        r.appendChild(when);

        var act = el("div", "dt-exc-when");
        act.appendChild(el("span", "", "Appliquer"));
        var as = document.createElement("select");
        a.weeks.forEach(function (w) { as.appendChild(new Option("la semaine type " + w.name, "week:" + w.id)); });
        as.appendChild(new Option("toujours actif", "on"));
        as.appendChild(new Option("en pause (tout ignore)", "off"));
        as.value = x.action === "week" ? "week:" + x.week_id : x.action;
        as.addEventListener("change", function () {
            if (as.value.indexOf("week:") === 0) { x.action = "week"; x.week_id = as.value.slice(5); }
            else { x.action = as.value; delete x.week_id; }
            planDirty();
        });
        act.appendChild(as);
        r.appendChild(act);
        return r;
    }

    /* Onglet Calendrier : apercu du planning en cours d'edition */
    function planPayload() {
        var g = plan.g;
        return {
            name: (g.name || "").trim(), color: g.color,
            members: (g.members || []).map(function (m) { return { camera_id: m.camera_id, channel: m.channel }; }),
            arming: { mode: plan.a.mode, weeks: plan.a.weeks, default_week: plan.a.default_week,
                exceptions: plan.a.exceptions, holidays: plan.a.holidays },
            field_dispatch: g.field_dispatch || FD_DEFAULTS,
        };
    }
    function renderCalendar(pane) {
        var nav = el("div", "dt-cal-nav");
        var prev = el("button", "dt-icon-btn"); prev.type = "button"; prev.appendChild(icon("chevron_left"));
        var next = el("button", "dt-icon-btn"); next.type = "button"; next.appendChild(icon("chevron_right"));
        var y = +plan.month.slice(0, 4), m = +plan.month.slice(5, 7);
        var title = el("b", "", new Date(y, m - 1, 15).toLocaleDateString("fr-FR", { month: "long", year: "numeric" }));
        function shift(n) { var d = new Date(y, m - 1 + n, 15); plan.month = d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2); setPlanTab("calendar"); }
        prev.addEventListener("click", function () { shift(-1); });
        next.addEventListener("click", function () { shift(1); });
        nav.appendChild(prev); nav.appendChild(title); nav.appendChild(next);
        pane.appendChild(nav);
        var box = el("div", "dt-cal");
        box.appendChild(el("div", "dt-skel"));
        pane.appendChild(box);
        var side = el("div", "dt-cal-changes");
        pane.appendChild(side);
        send("POST", API.groups + "/preview?month=" + plan.month, planPayload()).then(function (r) {
            box.textContent = "";
            ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."].forEach(function (d) { box.appendChild(el("span", "dt-cal-dow", d)); });
            var first = new Date(r.days[0].date + "T12:00:00");
            for (var k = 0; k < (first.getDay() + 6) % 7; k++) box.appendChild(el("span", "dt-cal-pad"));
            var todayKey = new Date().toLocaleDateString("fr-CA", { timeZone: TZ });
            r.days.forEach(function (d) {
                var c = el("div", "dt-cal-day src-" + d.source + (d.date === todayKey ? " is-today" : ""));
                var col = d.source === "exception" ? "#f97316" : d.source === "holiday" ? "#dc2626" : d.kind === "off" ? "#94a3b8" : d.week_id ? weekColor(d.week_id) : "#16a34a";
                c.style.setProperty("--dc", col);
                c.appendChild(el("b", "", String(+d.date.slice(8))));
                c.appendChild(el("span", "dt-cal-lbl", d.holiday && d.source !== "holiday" ? d.label + " (" + d.holiday + ")" : d.label));
                var bar = el("div", "dt-cal-bar");
                d.spans.forEach(function (s) {
                    var a0 = (+s[0].slice(0, 2) * 60 + +s[0].slice(3)) / 1440, a1 = (+s[1].slice(0, 2) * 60 + +s[1].slice(3)) / 1440;
                    var seg = el("i"); seg.style.left = (a0 * 100) + "%"; seg.style.width = ((a1 - a0) * 100) + "%";
                    bar.appendChild(seg);
                });
                c.appendChild(bar);
                c.title = d.date.split("-").reverse().join("/") + " - " + d.label + "\n" + (d.spans.length ? d.spans.map(function (s) { return s[0] + "-" + s[1]; }).join(", ") : "inactif toute la journee");
                box.appendChild(c);
            });
            side.textContent = "";
            side.appendChild(el("div", "dt-sec", "Prochains changements (14 jours)"));
            if (!r.changes.length) side.appendChild(el("p", "dt-help", "Aucun changement : " + (plan.a.mode === "always" ? "toujours actif." : plan.a.mode === "off" ? "en pause." : "etat constant.")));
            r.changes.forEach(function (ch) {
                var it = el("div", "dt-cal-change");
                it.appendChild(el("span", "dt-gstate " + (ch.active ? "is-on" : "is-off"), ch.active ? "Actif" : "Inactif"));
                it.appendChild(el("span", "", "a partir du " + fmtDay(ch.at) + " " + fmtHM(ch.at)));
                side.appendChild(it);
            });
            var lg = el("div", "dt-legend");
            plan.a.weeks.forEach(function (w) { var s = el("span"); var i = el("i"); i.style.background = weekColor(w.id); s.appendChild(i); s.appendChild(document.createTextNode(w.name)); lg.appendChild(s); });
            [["#f97316", "Exception"], ["#dc2626", "Jour ferie"], ["#94a3b8", "En pause"]].forEach(function (x) { var s = el("span"); var i = el("i"); i.style.background = x[0]; s.appendChild(i); s.appendChild(document.createTextNode(x[1])); lg.appendChild(s); });
            side.appendChild(lg);
        }).catch(function (e) {
            box.textContent = "";
            box.appendChild(el("p", "dt-help", "Apercu impossible : " + e.message));
        });
    }

    function savePlan() {
        var g = plan.g, body = planPayload();
        if (!body.name) { toast("warning", "Donnez un nom au groupe"); return; }
        var btn = $("dt-plan-save"); btn.disabled = true;
        (g._id ? send("PUT", API.groups + "/" + g._id, body) : send("POST", API.groups, body)).then(function () {
            toast("success", "Groupe enregistre");
            $("dt-plan").close();
            return loadConfig().then(function () {
                if (S.edit) renderConfig(); refreshAll();
                document.dispatchEvent(new CustomEvent("ia:groups-changed"));
            });
        }).catch(function (e) { toast("error", e.message); }).then(function () { btn.disabled = false; });
    }

    function bindPlan() {
        Array.prototype.forEach.call(document.querySelectorAll("#dt-plan-tabs button"), function (b) {
            b.addEventListener("click", function () { setPlanTab(b.dataset.tab); });
        });
        $("dt-plan-save").addEventListener("click", savePlan);
        function closePlan() {
            if ($("dt-plan-msg").textContent) {
                showConfirmToast("Fermer sans enregistrer les modifications ?", { okLabel: "Fermer", type: "warning" }).then(function (ok) { if (ok) $("dt-plan").close(); });
            } else $("dt-plan").close();
        }
        $("dt-plan-cancel").addEventListener("click", closePlan);
        $("dt-plan-close").addEventListener("click", closePlan);
        $("dt-plan").addEventListener("cancel", function (e) { e.preventDefault(); closePlan(); });
        $("dt-plan-delete").addEventListener("click", function () {
            var g = plan.g;
            showConfirmToast("Supprimer le groupe " + g.name + " ? Ses cameras redeviennent actives en permanence si elles ne sont dans aucun autre groupe.", { okLabel: "Supprimer", type: "warning" }).then(function (ok) {
                if (!ok) return;
                send("DELETE", API.groups + "/" + g._id).then(function () {
                    toast("success", "Groupe supprime");
                    $("dt-plan").close();
                    return loadConfig().then(function () { if (S.edit) renderConfig(); });
                }).catch(function (e) { toast("error", e.message); });
            });
        });
    }

    function openZoneForm(z) {
        S.cfgTab = "zones";
        if (!S.edit) setEdit(true);
        setEditZone(JSON.parse(JSON.stringify(z)));
        renderConfig();
        redrawMap();
    }

    // Saisie ecrite au fil de l'eau dans z (S.editZone) : refaire le contour ne
    // perd ni le nom ni les cameras choisies
    function zoneForm(z) {
        z.links = z.links || [];
        var f = el("div", "dt-zone-form");
        var id = el("div", "dt-zone-id");
        var ln = el("label", "", "Nom de la zone");
        var n = document.createElement("input"); n.type = "text"; n.value = z.name; n.maxLength = 60; n.placeholder = "Ex. Portail Houx";
        n.addEventListener("input", function () { z.name = n.value; });
        ln.appendChild(n); id.appendChild(ln);
        var lc = el("label", "", "Couleur");
        var c = document.createElement("input"); c.type = "color"; c.value = z.color || "#d97706";
        c.addEventListener("input", function () { z.color = c.value; if (S.editShape) S.editShape.setStyle({ color: c.value, fillColor: c.value }); });
        lc.appendChild(c); id.appendChild(lc);
        f.appendChild(id);

        function linkOf(ch) { return z.links.filter(function (l) { return l.camera_id === ch.camera_id && l.channel === ch.channel; })[0]; }
        function setLink(ch, on) {
            var l = linkOf(ch);
            if (on && !l) z.links.push({ camera_id: ch.camera_id, channel: ch.channel, regions: [] });
            if (!on && l) z.links.splice(z.links.indexOf(l), 1);
        }
        f.appendChild(el("div", "dt-sec", "Cameras qui surveillent cette zone"));
        var chips = el("div", "dt-zone-groups"), list = el("div", "dt-zone-cams"), more = fold("", null, false), q = "";
        function members(g) { return S.config.channels.filter(function (ch) { return (ch.groups || []).indexOf(g._id) >= 0; }); }
        function sync() {
            chips.textContent = "";
            S.config.groups.forEach(function (g) {
                var ms = members(g), k = ms.filter(linkOf).length;
                if (!ms.length) return;
                var b = el("button", "dt-gchip" + (k === ms.length ? " is-on" : k ? " is-part" : "")); b.type = "button";
                b.style.setProperty("--gc", gColor(g)); b.setAttribute("aria-pressed", k === ms.length ? "true" : k ? "mixed" : "false");
                b.appendChild(swatch(gColor(g))); b.appendChild(document.createTextNode(g.name + " (" + k + "/" + ms.length + ")"));
                b.addEventListener("click", function () { var on = k < ms.length; ms.forEach(function (ch) { setLink(ch, on); }); sync(); });
                chips.appendChild(b);
            });
            more.firstChild.textContent = z.links.length + (z.links.length > 1 ? " canaux" : " canal") + " choisi" + (z.links.length > 1 ? "s" : "") + " - choisir un par un";
            list.textContent = "";
            S.config.channels.slice().sort(function (a, b) { return !!linkOf(b) - !!linkOf(a); }).forEach(function (ch) {
                var name = ch.camera_name + " - " + ch.channel_name, l = linkOf(ch);
                if (q && norm(name).indexOf(q) < 0) return;
                var r = el("label", "dt-link-row");
                var cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = !!l;
                cb.addEventListener("change", function () { setLink(ch, cb.checked); sync(); });
                r.appendChild(cb); r.appendChild(el("span", "", name));
                if (l) {
                    var rg = document.createElement("input"); rg.type = "text"; rg.placeholder = "zones cam."; rg.title = "Numeros des zones de la camera (ex. 1,2), vide = toutes";
                    rg.value = (l.regions || []).join(",");
                    rg.addEventListener("input", function () { l.regions = rg.value.split(/[ ,;]+/).filter(Boolean); });
                    r.appendChild(rg);
                }
                list.appendChild(r);
            });
        }
        f.appendChild(el("p", "dt-help", "Cliquez un groupe pour prendre toutes ses cameras." + (z._id ? "" : " Les cameras situees dans le contour sont deja choisies.")));
        f.appendChild(chips);
        more.appendChild(searchBox("Chercher une camera", "", function (v) { q = norm(v); sync(); }));
        more.appendChild(list);
        more.appendChild(el("p", "dt-help", "Camera multi-capteurs : decochez les canaux qui ne filment pas cette zone. Si un canal a plusieurs zones de detection sur la camera, indiquez leurs numeros."));
        f.appendChild(more);
        sync();

        var acts = el("div", "dt-actions dt-zone-acts");
        var save = el("button", "dt-btn dt-btn-primary", z._id ? "Enregistrer" : "Creer la zone"); save.type = "button";
        save.addEventListener("click", function () {
            if (!z.name.trim()) { toast("warning", "Donnez un nom a la zone"); n.focus(); return; }
            var body = { name: z.name.trim(), color: z.color, polygon: z.polygon, links: z.links, notes: z.notes || "" };
            save.disabled = true;
            (z._id ? send("PUT", API.zones + "/" + z._id, body) : send("POST", API.zones, body)).then(function () {
                toast("success", "Zone enregistree");
                setEditZone(null);
                return loadConfig().then(function () { renderConfig(); refreshAll(); });
            }).catch(function (e) { save.disabled = false; toast("error", e.message); });
        });
        acts.appendChild(save);
        var cancel = el("button", "dt-btn", "Annuler"); cancel.type = "button";
        cancel.addEventListener("click", function () { setEditZone(null); renderConfig(); redrawMap(); });
        acts.appendChild(cancel);
        var redraw = el("button", "dt-btn", "Refaire le contour"); redraw.type = "button";
        redraw.addEventListener("click", function () { startDrawing(S.editZone); });
        acts.appendChild(redraw);
        if (z._id) {
            var del = el("button", "dt-btn dt-btn-danger", "Supprimer"); del.type = "button";
            del.addEventListener("click", function () {
                showConfirmToast("Supprimer la zone " + z.name + " ? Les intrusions sont conservees.", { okLabel: "Supprimer", type: "warning" }).then(function (ok) {
                    if (!ok) return;
                    send("DELETE", API.zones + "/" + z._id).then(function () {
                        setEditZone(null); toast("success", "Zone supprimee");
                        return loadConfig().then(function () { renderConfig(); refreshAll(); });
                    }).catch(function (e) { toast("error", e.message); });
                });
            });
            acts.appendChild(del);
        }
        f.appendChild(acts);
        return f;
    }

    function onMapClick(e) {
        if (!S.edit) return;
        if (S.placing) {
            var dv = devById(S.placing);
            stopPlacing();
            if (dv) savePosition(dv, e.latlng.lat, e.latlng.lng);
            return;
        }
        if (S.drawing) {
            // Second clic d'un double-clic : meme endroit, pas un nouveau sommet
            var last = S.drawing.points[S.drawing.points.length - 1];
            if (last && map.latLngToContainerPoint(last).distanceTo(e.containerPoint) < 6) return;
            S.drawing.points.push(e.latlng);
            renderDrawing();
        }
    }

    /* ---------------- evenements ---------------- */
    function bind() {
        Array.prototype.forEach.call(document.querySelectorAll("#dt-period button"), function (b) {
            b.addEventListener("click", function () {
                setMode(b.dataset.period, isDaily());  // Jour <-> Nuit : meme date
                setDay(S.date);
            });
        });
        $("dt-prev").addEventListener("click", function () { stepDay(-1); });
        $("dt-next").addEventListener("click", function () { stepDay(1); });
        $("dt-today").addEventListener("click", function () { setDay(""); });
        $("dt-day-btn").addEventListener("click", function () {
            var i = $("dt-date");
            try { i.showPicker(); } catch (e) { i.focus(); i.click(); }
        });
        $("dt-date").addEventListener("change", function () {
            if (!this.value) return;
            if (!isDaily()) setMode("day");
            setDay(this.value);
        });
        $("dt-feed-hide").addEventListener("click", function () { setFeed(false, true); });
        $("dt-feed-show").addEventListener("click", function () { setFeed(true, true); });
        $("dt-ep-prev").addEventListener("click", function () { var x = neighbour(-1); if (x) openDetail(x.id); });
        $("dt-ep-next").addEventListener("click", function () { var x = neighbour(1); if (x) openDetail(x.id); });
        Array.prototype.forEach.call(document.querySelectorAll("#dt-cfg-tabs button"), function (b) {
            b.addEventListener("click", function () { setCfgTab(b.dataset.cfg); });
        });
        Array.prototype.forEach.call(document.querySelectorAll("#dt-type button"), function (b) {
            b.addEventListener("click", function () {
                S.type = b.dataset.type;
                Array.prototype.forEach.call(document.querySelectorAll("#dt-type button"), function (x) { x.classList.toggle("active", x === b); });
                updateFilterCount();
                refreshAll();
            });
        });
        $("dt-zone").addEventListener("change", function () { S.zone = this.value; updateFilterCount(); refreshAll(); });
        $("dt-camera").addEventListener("change", function () { S.camera = this.value; updateFilterCount(); refreshAll(); });
        $("dt-status").addEventListener("change", function () { S.status = this.value; updateFilterCount(); refreshAll(); });
        $("dt-ai").addEventListener("change", function () { S.ai = this.value; updateFilterCount(); refreshAll(); });
        $("dt-planning").addEventListener("change", function () { S.planning = this.value; updateFilterCount(); refreshAll(); });
        $("dt-groupby").addEventListener("change", function () { S.groupBy = this.value; renderList(); });
        $("dt-group").addEventListener("change", function () { S.grp = this.value; updateFilterCount(); refreshAll(); renderLegend(); });
        // Telephone : onglets, filtres replies, actualisation, glisser dans la visionneuse
        Array.prototype.forEach.call(document.querySelectorAll("#dt-tabs button"), function (b) {
            b.addEventListener("click", function () { setView(b.dataset.view); });
        });
        $("dt-filters-toggle").addEventListener("click", function () {
            var open = $("dt-filters").classList.toggle("is-open");
            this.setAttribute("aria-expanded", open ? "true" : "false");
        });
        $("dt-refresh-btn").addEventListener("click", function () { loadConfig(); refreshAll(); toast("info", "Actualise"); });
        onSwipe($("dt-lightbox"), function (d) { if (lb && lb.photos.length > 1) lbGo(d); });
        $("dt-seen-all").addEventListener("click", function () {
            var ids = S.items.filter(function (x) { return x.status === "new"; }).map(function (x) { return x.id; });
            if (!ids.length) { toast("info", "Aucune nouvelle intrusion affichee"); return; }
            send("POST", API.status, { ids: ids, status: "seen" }).then(function (r) {
                toast("success", r.modified + " intrusion(s) marquee(s) vue(s)");
                refreshAll();
            }).catch(function (e) { toast("error", e.message); });
        });
        $("dt-detail-close").addEventListener("click", function () { closeDetail(); });
        $("dt-edit-btn").addEventListener("click", function () { setEdit(!S.edit); });
        $("dt-config-close").addEventListener("click", function () { setEdit(false); });
        $("dt-lightbox").addEventListener("click", closeLightbox);
        document.addEventListener("keydown", function (e) {
            var tag = (e.target && e.target.tagName) || "";
            if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
            // Galerie : fleches gauche / droite, Z = scene / zoom (visionneuse)
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                var d = e.key === "ArrowLeft" ? -1 : 1;
                if (!$("dt-lightbox").hidden && lb && lb.photos.length > 1) { e.preventDefault(); lbGo(d); }
                else if (!$("dt-detail").hidden) { if (gallery && gallery.photos.length > 1) { e.preventDefault(); gallery.go(gallery.idx + d); } }
                // Sans fiche ouverte : jour precedent / suivant (la carte garde ses fleches)
                else if ($("dt-lightbox").hidden && !S.edit && !document.querySelector("dialog[open]") &&
                         document.body.classList.contains("ia-mode-intrusions") && !$("dt-map").contains(e.target)) { e.preventDefault(); stepDay(d); }
                return;
            }
            if ((e.key === "z" || e.key === "Z") && !$("dt-lightbox").hidden && lb) {
                lb.mode = lb.mode === "zoom" ? "scene" : "zoom"; renderLightbox(); return;
            }
            if (S.drawing && e.key === "Backspace") { e.preventDefault(); undoPoint(); return; }
            if (S.drawing && e.key === "Enter" && tag !== "BUTTON") { finishDrawing(); return; }
            if (e.key !== "Escape") return;
            if (!$("dt-lightbox").hidden) closeLightbox();
            else if (S.drawing) abandonDrawing();
            else if (S.placing) { stopPlacing(); renderConfig(); }
            else if (!$("dt-detail").hidden) closeDetail();
        });
    }

    function poll() {
        if (document.hidden) return;
        // Etat d'activation des groupes (programme horaire) toutes les 30 s
        if (++S.pollN % 3 === 0) loadConfig();
        if (isPast()) return;
        if (S.pollN % 6 === 0) { renderNav(); loadDays(); }  // minuit : le jour suivi avance seul
        loadOverview();
        // Rafraichit la premiere page (episodes en cours : duree, photos)
        if (!S.next || S.items.length <= 60) loadList(true);
    }

    function init() {
        initMap();
        bind();
        bindPlan();
        var fo = null; try { fo = localStorage.getItem("dt-feed"); } catch (e) { /* stockage bloque */ }
        if (fo === "0") setFeed(false);
        renderNav();
        PHONE_MQ.addEventListener("change", function () {
            if (map) setTimeout(function () { map.invalidateSize(); }, 80);
        });
        loadConfig().then(function () {
            fitAll(); refreshAll();
            // Lien d'une alerte (centrale, WhatsApp) : /detection?episode=<id>
            var ep = new URLSearchParams(location.search).get("episode");
            if (ep && /^[0-9a-f]{24}$/.test(ep)) {
                openDetail(ep, true);
                history.replaceState(null, "", location.pathname);
            }
        });
        setInterval(poll, POLL_MS);
        document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
    }

    // Pour la page IA (ia_capture.js : trafic, galerie) : plannings (groupes)
    // et fiche d'une intrusion
    window.IADetection = {
        config: function () { return S.config; },
        reloadConfig: function () { return loadConfig(); },
        openGroup: function (gid, members) {
            var g = (S.config.groups || []).filter(function (x) { return x._id === gid; })[0];
            if (!g) { g = newGroupDraft(); g.members = members || []; }
            openPlan(g);
        },
        // Filtre "camera" du mode Intrusions (cle "<id>:*" = tous les canaux) ;
        // planning : "" (dans le planning), "off", "all" ; absent = inchange
        filterCamera: function (key, planning) {
            var sel = $("dt-camera"), id = String(key || "").split(":")[0];
            // Appareil a un seul canal : son option est "<id>:<canal>"
            var opt = sel && Array.prototype.filter.call(sel.options, function (o) { return o.value.indexOf(id + ":") === 0; })[0];
            // Les compteurs de la carte globale sont ceux du jour
            setMode("day");
            S.camera = opt ? opt.value : (key || "");
            if (sel) sel.value = S.camera;
            if (planning != null) {
                S.planning = planning;
                if ($("dt-planning")) $("dt-planning").value = planning;
            }
            updateFilterCount();
        },
        // opts.back {onBack, onNext, hasNext} : fiche ouverte depuis la galerie
        openEpisode: function (id, opts) {
            back = opts && opts.back ? Object.assign({ id: id }, opts.back) : null;
            setView("list"); this.refresh(); openDetail(id);
        },
        refresh: function () {
            refreshAll();
            if (!map) return;
            map.invalidateSize();
            if (needFit) fitAll();
            setTimeout(function () { map.invalidateSize(); }, 50);
        },
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
