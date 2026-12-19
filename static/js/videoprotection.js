/* Dossier videoprotection (/videoprotection) : tri des vues, rapprochement
 * 2025, synthese, angles a dessiner, cameras de piste, references.
 * API : videoprotection/routes.py. Aucune camera n'est contactee. */
(function () {
    "use strict";

    var S = { d: null, rapp: null, sel: {}, psel: {}, tab: "tri", byCle: {} };
    var ROLES = window.__vpRoles || [];
    var EDIT = ROLES.indexOf("saisie") >= 0;
    var CHAMPS = ["en_service", "regime", "entite", "permanence"];
    var CHAMP_LIB = { en_service: "En service", regime: "Regime", entite: "Entite", permanence: "Permanence" };

    function $(id) { return document.getElementById(id); }
    function esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
            return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
        });
    }
    function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ""; }
    function api(url, body) {
        var opt = { credentials: "same-origin", headers: {} };
        if (body !== undefined) {
            opt.method = "POST";
            opt.headers["Content-Type"] = "application/json";
            opt.headers["X-CSRFToken"] = csrf();
            opt.body = JSON.stringify(body);
        }
        return fetch(url, opt).then(function (r) {
            var ct = r.headers.get("content-type") || "";
            if (ct.indexOf("json") < 0) throw new Error("Session expiree : rechargez la page");
            return r.json().then(function (j) {
                if (!r.ok) throw new Error(j.error || ("Erreur " + r.status));
                return j;
            });
        });
    }
    function fail(e) { showToast("error", e.message || String(e)); }
    function frDate(s) {
        var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || "");
        return m ? m[3] + "/" + m[2] + "/" + m[1] : (s || "");
    }
    function nat(a, b) { return String(a).localeCompare(String(b), "fr", { numeric: true, sensitivity: "base" }); }

    function valLib(champ, v) {
        if (champ === "en_service") return v === true ? "En service" : v === false ? "Hors service" : "";
        var l = (S.d.listes[champ] || {});
        return l[v] || v || "";
    }

    // ------------------------------------------------------------ chargement
    function load() {
        return api("/api/videoprotection/etat").then(function (d) {
            S.d = d;
            S.byCle = {};
            d.vues.forEach(function (v) { S.byCle[v.cle] = v; });
            Object.keys(S.sel).forEach(function (k) { if (!S.byCle[k]) delete S.sel[k]; });
            fillFilters();
            renderHead();
            renderTri();
            renderSynth();
            renderAngles();
            renderPiste();
            renderRef();
        }).catch(fail);
    }

    function renderHead() {
        var d = S.d, t = d.totaux, u = d.campagne ? d.campagne.unite_compte : "vue";
        $("vp-totaux").innerHTML =
            '<span class="vp-tot' + (u === "vue" ? " is-unit" : "") + '" title="Unite de compte de la campagne : ' + (u === "vue" ? "vue" : "appareil") + '"><b>' + t.vues + "</b> vues</span>" +
            '<span class="vp-tot' + (u === "appareil" ? " is-unit" : "") + '"><b>' + t.appareils + "</b> appareils</span>" +
            '<span class="vp-tot vp-tot-piste" title="Cameras de piste exclues (jamais interrogees)">piste : ' +
            d.piste_totaux.vues + " vues / " + d.piste_totaux.appareils + " app. exclues" +
            (d.piste_totaux.incluses ? ", " + d.piste_totaux.incluses + " incluses" : "") + "</span>";
        var a = d.autorisation;
        $("vp-sub").textContent = a ? ("Autorisation " + a.numero + " (" + (a.totaux ? a.totaux.total : "?") + " cameras autorisees, a confirmer)") : "Aucune autorisation importee";
    }

    // ------------------------------------------------------------ tri
    function fillFilters() {
        var sites = {};
        S.d.vues.forEach(function (v) { sites[v.site || "(sans site)"] = 1; });
        var fs = $("vp-f-site"), cur = fs.value;
        fs.innerHTML = '<option value="">Tous les sites</option>' + Object.keys(sites).sort(nat).map(function (s) {
            return '<option value="' + esc(s) + '">' + esc(s) + "</option>";
        }).join("");
        fs.value = cur;
        CHAMPS.forEach(function (c) {
            var el = $("vp-f-" + c), cur2 = el.value;
            var vals = c === "en_service" ? [["v:true", "En service"], ["v:false", "Hors service"]]
                : Object.keys(S.d.listes[c]).map(function (k) { return ["v:" + k, S.d.listes[c][k]]; });
            el.innerHTML = '<option value="">' + CHAMP_LIB[c] + " : tout</option>" +
                '<option value="_aq">A qualifier</option><option value="_prop">Propose (a valider)</option><option value="_val">Valide</option>' +
                vals.map(function (o) { return '<option value="' + o[0] + '">' + esc(o[1]) + "</option>"; }).join("");
            el.value = cur2;
        });
        fillActionValues();
    }

    function fillActionValues() {
        var c = $("vp-act-champ").value, el = $("vp-act-valeur");
        var vals = c === "en_service" ? [["true", "En service"], ["false", "Hors service"]]
            : Object.keys(S.d.listes[c]).map(function (k) { return [k, S.d.listes[c][k]]; });
        el.innerHTML = vals.map(function (o) { return '<option value="' + o[0] + '">' + esc(o[1]) + "</option>"; }).join("");
    }

    function matches(v) {
        var q = $("vp-q").value.trim().toLowerCase();
        if (q) {
            var hay = (v.nom + " " + v.appareil + " " + v.site + " " + (v.ids_2025 || []).join(" ")).toLowerCase();
            if (hay.indexOf(q) < 0) return false;
        }
        var s = $("vp-f-site").value;
        if (s && (v.site || "(sans site)") !== s) return false;
        var t = $("vp-f-type").value;
        if (t === "ptz" && !v.ptz) return false;
        if (t === "fixe" && v.ptz) return false;
        if (t === "4g" && !v.cellulaire) return false;
        if (t === "hors" && !v.hors_seetec) return false;
        for (var i = 0; i < CHAMPS.length; i++) {
            var c = CHAMPS[i], f = $("vp-f-" + c).value, ch = v.champs[c];
            if (!f) continue;
            if (f === "_aq" && ch) return false;
            if (f === "_prop" && !(ch && ch.etat === "propose")) return false;
            if (f === "_val" && !(ch && ch.etat === "valide")) return false;
            if (f.indexOf("v:") === 0 && !(ch && String(ch.v) === f.slice(2))) return false;
        }
        var p = $("vp-f-presence").value;
        if (p === "aucune" ? v.presence : (p && v.presence !== p)) return false;
        var a = $("vp-f-angle").value;
        if ((a === "oui" && !v.angle) || (a === "non" && v.angle)) return false;
        return true;
    }

    function cellChamp(v, c) {
        var ch = v.champs[c];
        if (!ch) return '<td><span class="vp-aq">a qualifier</span></td>';
        var tip = (ch.etat === "valide" ? "Valide" : "Propose") + (ch.src ? " : " + ch.src : "") + (ch.by ? " (" + ch.by + ")" : "");
        return '<td title="' + esc(tip) + '"><span class="vp-val">' + esc(valLib(c, ch.v)) + '</span> <span class="vp-badge ' +
            (ch.etat === "valide" ? "is-val" : "is-prop") + '">' + (ch.etat === "valide" ? "valide" : "propose") + "</span></td>";
    }

    function visibleTri() { return S.d.vues.filter(matches); }

    function renderTri() {
        var rows = visibleTri(), html = [];
        rows.forEach(function (v) {
            var flags = (v.cellulaire ? '<span class="vp-flag">4G</span>' : "") +
                (v.hors_seetec ? '<span class="vp-flag is-warn" title="Ajoute a la main dans Cockpit, absent de l\'export SeeTec">hors SeeTec</span>' : "") +
                (v.canal_non_declare ? '<span class="vp-flag is-warn" title="Aucun canal en base : a completer dans la page Cameras">canal non declare</span>' : "") +
                (v.piste ? '<span class="vp-flag is-warn">piste incluse</span>' : "");
            var pres = v.presence === "validee" ? '<span class="vp-badge is-val">' + esc((v.ids_2025 || []).join(", ")) + "</span>"
                : v.presence === "proposee" ? '<span class="vp-badge is-prop" title="Rapprochement propose">' + esc((v.ids_2025 || []).join(", ")) + "</span>"
                    : '<span class="vp-muted">-</span>';
            html.push('<tr data-cle="' + esc(v.cle) + '"' + (S.sel[v.cle] ? ' class="is-sel"' : "") + ">" +
                '<td class="vp-col-chk"><input type="checkbox"' + (S.sel[v.cle] ? " checked" : "") + (EDIT ? "" : " disabled") + "></td>" +
                '<td><div class="vp-vue">' + esc(v.nom) + "</div><div class=\"vp-sub2\">" + esc(v.appareil) + " &middot; canal " + esc(v.canal) + " " + flags + "</div></td>" +
                "<td>" + esc(v.site || "-") + "</td>" +
                "<td>" + (v.ptz ? "PTZ" : "Fixe") + "</td>" +
                CHAMPS.map(function (c) { return cellChamp(v, c); }).join("") +
                "<td>" + pres + "</td>" +
                "<td>" + (v.angle ? '<span class="material-symbols-outlined vp-ok">check</span>' : '<span class="vp-muted">non</span>') + "</td></tr>");
        });
        $("vp-table-tri").tBodies[0].innerHTML = html.join("") || '<tr><td colspan="10" class="vp-empty">Aucune vue pour ces filtres</td></tr>';
        var all = rows.length && rows.every(function (v) { return S.sel[v.cle]; });
        $("vp-chk-all").checked = !!all;
        $("vp-chk-all").disabled = !EDIT;
        $("vp-sub").dataset.count = rows.length;
        updateBar(rows.length);
    }

    function updateBar(shown) {
        var n = Object.keys(S.sel).length;
        $("vp-sel-count").textContent = n;
        $("vp-actionbar").hidden = !EDIT || !n;
        var a = S.d.autorisation;
        $("vp-sub").textContent = (shown != null ? shown + " vue(s) affichee(s)" : "") +
            (a ? " - autorisation " + a.numero + " (" + (a.totaux ? a.totaux.total : "?") + " cameras autorisees, a confirmer)" : "");
    }

    function lot(body, msg) {
        var uuids = Object.keys(S.sel).map(function (k) { return S.byCle[k] && S.byCle[k].uuid; }).filter(Boolean);
        if (!uuids.length) return;
        body.uuids = uuids;
        return showConfirmToast(msg.replace("{n}", uuids.length), { okLabel: "Appliquer", cancelLabel: "Annuler" }).then(function (ok) {
            if (!ok) return;
            return api("/api/videoprotection/vues/lot", body).then(function (r) {
                showToast("success", r.modifiees + " vue(s) modifiee(s)");
                return load();
            });
        }).catch(fail);
    }

    // ------------------------------------------------------------ rapprochement
    function loadRapp() {
        return api("/api/videoprotection/rapprochement").then(function (r) {
            S.rapp = r;
            $("vp-rapp-ref").textContent = r.reference || "?";
            var st = {};
            r.lignes.forEach(function (l) { st[l.statut] = 1; });
            var sel = $("vp-r-statut"), cur = sel.value;
            sel.innerHTML = '<option value="">Tous les statuts</option>' + Object.keys(st).sort(nat).map(function (s) {
                return '<option value="' + esc(s) + '">' + esc(s) + "</option>";
            }).join("");
            sel.value = cur;
            $("vp-choix").innerHTML = r.choix.map(function (c) { return '<option value="' + esc(c.lib) + '">'; }).join("");
            renderRapp();
        }).catch(fail);
    }

    function renderRapp() {
        if (!S.rapp) return;
        var q = $("vp-rq").value.trim().toLowerCase(), st = $("vp-r-statut").value, dec = $("vp-r-dec").value;
        var rows = S.rapp.lignes.filter(function (l) {
            if (q && (l.nom_2025 + " " + (l.vue || "") + " " + (l.appareil || "") + " " + l.ligne).toLowerCase().indexOf(q) < 0) return false;
            if (st && l.statut !== st) return false;
            if (dec === "aucune" ? l.decision : (dec && l.decision !== dec)) return false;
            return true;
        });
        var aDecider = S.rapp.lignes.filter(function (l) { return !l.decision; }).length;
        $("vp-r-count").textContent = rows.length + " ligne(s) affichee(s), " + aDecider + " a decider sur " + S.rapp.lignes.length;
        $("vp-table-rapp").tBodies[0].innerHTML = rows.map(function (l) {
            var vue = l.vue ? '<div class="vp-vue">' + esc(l.vue) + '</div><div class="vp-sub2">' + esc(l.appareil) + " &middot; canal " + esc(l.canal) + "</div>"
                : '<span class="vp-muted">aucune</span>';
            var d;
            if (l.decision) {
                d = '<span class="vp-badge ' + (l.decision === "confirme" ? "is-val" : "is-rej") + '" title="' + esc(l.decide_par) + '">' +
                    (l.decision === "confirme" ? "confirme" : "rejete") + "</span>" +
                    (EDIT ? ' <button class="vp-mini" data-dec="annuler" type="button">annuler</button>' : "");
            } else if (EDIT) {
                d = (l.vue ? '<button class="vp-mini is-ok" data-dec="confirme" type="button" title="Confirmer">confirmer</button> ' +
                    '<button class="vp-mini is-ko" data-dec="rejete" type="button" title="Rejeter">rejeter</button> ' : "") +
                    '<span class="vp-relier"><input list="vp-choix" placeholder="Relier a..."><button class="vp-mini" data-dec="relier" type="button">relier</button></span>';
            } else d = '<span class="vp-muted">a decider</span>';
            return '<tr data-id="' + esc(l.id) + '"><td>' + l.ligne + "</td><td>" + esc(l.nom_2025) +
                (l.anomalie ? '<div class="vp-sub2 is-warn">' + esc(l.anomalie) + "</div>" : "") + "</td><td>" + esc(l.type_2025) +
                "</td><td>" + vue + "</td><td>" + esc(l.statut) + "</td><td>" + (l.ecart_m != null ? Math.round(l.ecart_m) + " m" : "-") +
                "</td><td>" + esc(l.source) + (l.repere_2026 ? " (" + esc(l.repere_2026) + ")" : "") + "</td><td>" + d + "</td></tr>";
        }).join("") || '<tr><td colspan="8" class="vp-empty">Aucune ligne</td></tr>';
    }

    // ------------------------------------------------------------ synthese
    function renderSynth() {
        var t = S.d.tableau, tb = $("vp-table-synth");
        tb.tBodies[0].innerHTML = t.map(function (r) {
            return "<tr><td>" + esc(r.site) + "</td><td>" + r.type + "</td><td>" + r.cockpit + "</td><td>" + esc(r.inventaire_2025) +
                '</td><td class="num">' + r.vues + '</td><td class="num">' + r.appareils + "</td></tr>";
        }).join("");
        tb.tFoot.innerHTML = '<tr><td colspan="4">Total du dossier (hors piste' + (S.d.piste_totaux.incluses ? ", piste incluse comprise" : "") +
            ')</td><td class="num">' + S.d.totaux.vues + '</td><td class="num">' + S.d.totaux.appareils + "</td></tr>" +
            '<tr class="vp-muted"><td colspan="4">Cameras de piste exclues (non interrogees)</td><td class="num">' +
            (S.d.piste_totaux.vues - S.d.piste_totaux.incluses) + '</td><td class="num">' + S.d.piste_totaux.appareils + "</td></tr>";
    }

    // ------------------------------------------------------------ angles
    function renderAngles() {
        var cnt = {};
        S.d.angles.forEach(function (a) { cnt[a.priorite_lib] = (cnt[a.priorite_lib] || 0) + 1; });
        $("vp-angles-chips").innerHTML = '<span class="vp-chip"><b>' + S.d.angles.length + "</b> vues sans angle</span>" +
            Object.keys(cnt).map(function (k) { return '<span class="vp-chip">' + esc(k) + " : <b>" + cnt[k] + "</b></span>"; }).join("");
        $("vp-table-angles").tBodies[0].innerHTML = S.d.angles.map(function (a, i) {
            var v = S.byCle[a.cle] || {}, reg = (v.champs || {}).regime;
            return "<tr><td>" + (i + 1) + '</td><td><span class="vp-prio p' + a.priorite + '">' + esc(a.priorite_lib) + "</span></td><td>" +
                '<div class="vp-vue">' + esc(v.nom) + '</div><div class="vp-sub2">' + esc(v.appareil) + " &middot; canal " + esc(v.canal) + "</div></td><td>" +
                esc(v.site || "-") + "</td><td>" + (v.ptz ? "PTZ" : "Fixe") + "</td><td>" +
                (reg ? esc(valLib("regime", reg.v)) + " (" + (reg.etat === "valide" ? "valide" : "propose") + ")" : '<span class="vp-aq">a qualifier</span>') + "</td></tr>";
        }).join("") || '<tr><td colspan="6" class="vp-empty">Toutes les vues ont un angle</td></tr>';
    }

    // ------------------------------------------------------------ piste
    function renderPiste() {
        var p = S.d.piste;
        $("vp-piste-motif").textContent = p.length ? "Motif propose : " + p[0].motif : "Aucune camera de piste en base.";
        var nval = p.filter(function (x) { return x.etat === "valide"; }).length;
        $("vp-p-count").textContent = p.length + " vue(s), " + S.d.piste_totaux.appareils + " appareil(s) ; motif valide pour " + nval + ", incluses : " + S.d.piste_totaux.incluses;
        ["vp-p-valider", "vp-p-inclure", "vp-p-exclure"].forEach(function (id) { $(id).disabled = !EDIT; });
        $("vp-table-piste").tBodies[0].innerHTML = p.map(function (x) {
            return '<tr data-uuid="' + esc(x.uuid) + '"><td class="vp-col-chk"><input type="checkbox"' + (S.psel[x.uuid] ? " checked" : "") + (EDIT ? "" : " disabled") + "></td><td>" +
                esc(x.appareil) + "</td><td>" + esc(x.nom) + " (canal " + esc(x.canal) + ")</td><td>" + esc(x.site || "-") + "</td><td>" +
                '<span class="vp-badge ' + (x.etat === "valide" ? "is-val" : "is-prop") + '">' + (x.etat === "valide" ? "valide" : "propose") + "</span></td><td>" +
                (x.inclure ? '<span class="vp-badge is-val">incluse</span>' : '<span class="vp-muted">exclue</span>') + "</td></tr>";
        }).join("") || '<tr><td colspan="6" class="vp-empty">Aucune</td></tr>';
    }

    function pisteLot(action, msg) {
        var uuids = Object.keys(S.psel);
        if (!uuids.length) { showToast("warning", "Cochez d'abord des cameras de piste"); return; }
        showConfirmToast(msg.replace("{n}", uuids.length), { okLabel: "Confirmer", cancelLabel: "Annuler" }).then(function (ok) {
            if (!ok) return;
            return api("/api/videoprotection/piste/lot", { uuids: uuids, action: action }).then(function (r) {
                showToast("success", r.modifiees + " vue(s) modifiee(s)");
                S.psel = {};
                return load();
            });
        }).catch(fail);
    }

    // ------------------------------------------------------------ reference
    function renderRef() {
        var a = S.d.autorisation, c = S.d.campagne;
        $("vp-card-aut").innerHTML = a ? ("<b>Autorisation " + esc(a.numero) + "</b><div>Arrete du " + esc(frDate(a.date)) + " (" + esc(a.etat === "a_confirmer" ? "a confirmer" : a.etat) + ")</div>" +
            (a.totaux ? "<div>" + a.totaux.total + " cameras : " + a.totaux.interieures + " interieures, " + a.totaux.exterieures + " exterieures, " + a.totaux.voie_publique + " voie publique</div>" : "")) : "<b>Aucune autorisation importee</b>";
        if (c) {
            var et = c.etats || {};
            $("vp-card-camp").innerHTML = "<b>" + esc(c.nom) + "</b><div>Statut : " + esc(c.statut) + "</div>" +
                "<div>Champs du Cerfa : " + (et.a_confirmer || 0) + " a confirmer, " + (et.a_fournir || 0) + " a fournir, " + (et.calcule || 0) + " calcules</div>" +
                '<label class="vp-unit">Unite de compte : <select id="vp-unite"' + (EDIT ? "" : " disabled") + ">" +
                Object.keys(S.d.listes.unites).map(function (k) { return '<option value="' + k + '"' + (k === c.unite_compte ? " selected" : "") + ">" + esc(S.d.listes.unites[k]) + "</option>"; }).join("") +
                "</select></label><div class=\"vp-sub2\">Les deux totaux restent toujours affiches.</div>";
        } else $("vp-card-camp").innerHTML = "<b>Aucune campagne</b>";
        $("vp-table-refs").tBodies[0].innerHTML = S.d.references.map(function (r) {
            return "<tr><td><b>" + esc(r.libelle) + "</b>" + (r.courant ? ' <span class="vp-badge is-val">en vigueur</span>' : ' <span class="vp-muted">remplacee</span>') +
                (r.note ? '<div class="vp-sub2">' + esc(r.note) + "</div>" : "") + "</td><td>" +
                '<span class="vp-badge ' + (r.statut === "confirme_prefecture" ? "is-val" : "is-prop") + '">' + esc(r.statut_lib) + "</span></td>" +
                '<td class="num">' + r.nb_lignes + "</td><td>" + esc(frDate(r.cree_le)) + "<div class=\"vp-sub2\">" + esc(r.cree_par) + "</div></td>" +
                '<td><code title="' + esc(r.sha256) + '">' + esc((r.sha256 || "").slice(0, 12)) + "</code> " +
                (r.integre ? '<span class="vp-badge is-val">intacte</span>' : '<span class="vp-badge is-rej">ALTEREE</span>') + "</td>" +
                '<td><button class="vp-mini" type="button" data-verif="' + esc(r.id) + '">verifier</button></td></tr>';
        }).join("");
        $("vp-nr-statut").innerHTML = Object.keys(S.d.listes.statuts_reference).map(function (k) {
            return '<option value="' + k + '">' + esc(S.d.listes.statuts_reference[k]) + "</option>";
        }).join("");
        $("vp-nr-statut").value = "provisoire_non_confirme";  // jamais "confirmee" par defaut
        $("vp-newref").hidden = !EDIT;
    }

    // ------------------------------------------------------------ evenements
    function bind() {
        document.querySelectorAll(".vp-tab").forEach(function (b) {
            b.addEventListener("click", function () {
                S.tab = b.dataset.tab;
                document.querySelectorAll(".vp-tab").forEach(function (x) { x.classList.toggle("is-on", x === b); });
                document.querySelectorAll(".vp-pane").forEach(function (p) { p.hidden = p.id !== "vp-pane-" + S.tab; });
                if (S.tab === "rapp" && !S.rapp) loadRapp();
                if (history.replaceState) history.replaceState(null, "", "#" + S.tab);
            });
        });
        var h = (location.hash || "").slice(1);
        var t = h && document.querySelector('.vp-tab[data-tab="' + h.replace(/[^a-z]/g, "") + '"]');
        if (t) t.click();
        ["vp-q", "vp-f-site", "vp-f-type", "vp-f-en_service", "vp-f-regime", "vp-f-entite", "vp-f-permanence", "vp-f-presence", "vp-f-angle"].forEach(function (id) {
            $(id).addEventListener(id === "vp-q" ? "input" : "change", renderTri);
        });
        $("vp-f-reset").addEventListener("click", function () {
            document.querySelectorAll("#vp-filters select, #vp-filters input").forEach(function (e) { e.value = ""; });
            renderTri();
        });
        $("vp-table-tri").addEventListener("change", function (e) {
            var tr = e.target.closest("tr[data-cle]");
            if (!tr || e.target.type !== "checkbox") return;
            if (e.target.checked) S.sel[tr.dataset.cle] = 1; else delete S.sel[tr.dataset.cle];
            tr.classList.toggle("is-sel", e.target.checked);
            $("vp-sel-count").textContent = Object.keys(S.sel).length;
            $("vp-actionbar").hidden = !Object.keys(S.sel).length;
        });
        $("vp-chk-all").addEventListener("change", function (e) {
            visibleTri().forEach(function (v) { if (e.target.checked) S.sel[v.cle] = 1; else delete S.sel[v.cle]; });
            renderTri();
        });
        $("vp-act-champ").addEventListener("change", fillActionValues);
        $("vp-act-valider").addEventListener("click", function () {
            lot({ action: "valider" }, "Valider les propositions (tous les champs) de {n} vue(s) ? Les champs sans proposition restent a qualifier.");
        });
        $("vp-act-definir").addEventListener("click", function () {
            var c = $("vp-act-champ").value, v = $("vp-act-valeur");
            lot({ action: "definir", champ: c, valeur: c === "en_service" ? v.value === "true" : v.value },
                CHAMP_LIB[c] + " = " + v.options[v.selectedIndex].text + " pour {n} vue(s) (valeur validee) ?");
        });
        $("vp-act-effacer").addEventListener("click", function () {
            var c = $("vp-act-champ").value;
            lot({ action: "effacer", champ: c }, "Retirer " + CHAMP_LIB[c] + " de {n} vue(s) ? La proposition automatique reviendra s'il y en a une.");
        });
        $("vp-act-none").addEventListener("click", function () { S.sel = {}; renderTri(); });

        ["vp-rq", "vp-r-statut", "vp-r-dec"].forEach(function (id) {
            $(id).addEventListener(id === "vp-rq" ? "input" : "change", renderRapp);
        });
        $("vp-table-rapp").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-dec]");
            if (!b) return;
            var tr = b.closest("tr"), dec = b.dataset.dec, body = { decision: dec };
            if (dec === "relier") {
                var lib = tr.querySelector(".vp-relier input").value;
                var c = S.rapp.choix.filter(function (x) { return x.lib === lib; })[0];
                if (!c) { showToast("warning", "Choisissez une vue dans la liste"); return; }
                body.vue_uuid = c.uuid;
            }
            api("/api/videoprotection/rapprochement/" + encodeURIComponent(tr.dataset.id), body)
                .then(function () { return Promise.all([loadRapp(), load()]); }).catch(fail);
        });

        $("vp-table-piste").addEventListener("change", function (e) {
            var tr = e.target.closest("tr[data-uuid]");
            if (!tr) return;
            if (e.target.checked) S.psel[tr.dataset.uuid] = 1; else delete S.psel[tr.dataset.uuid];
        });
        $("vp-p-all").addEventListener("change", function (e) {
            S.psel = {};
            if (e.target.checked) S.d.piste.forEach(function (x) { S.psel[x.uuid] = 1; });
            renderPiste();
        });
        $("vp-p-valider").addEventListener("click", function () { pisteLot("valider_motif", "Valider le motif d'exclusion pour {n} vue(s) de piste ?"); });
        $("vp-p-inclure").addEventListener("click", function () { pisteLot("inclure", "Inclure {n} vue(s) de piste dans le dossier ? Elles ne seront jamais interrogees, seule leur fiche est lue."); });
        $("vp-p-exclure").addEventListener("click", function () { pisteLot("exclure", "Exclure a nouveau {n} vue(s) de piste ?"); });

        $("vp-pane-ref").addEventListener("change", function (e) {
            if (e.target.id !== "vp-unite") return;
            api("/api/videoprotection/campagne/unite", { unite: e.target.value }).then(function () {
                showToast("success", "Unite de compte enregistree");
                return load();
            }).catch(fail);
        });
        $("vp-pane-ref").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-verif]");
            if (!b) return;
            api("/api/videoprotection/references/" + encodeURIComponent(b.dataset.verif) + "/verifier").then(function (r) {
                showToast(r.integre ? "success" : "error", r.integre ? "Empreinte verifiee : reference intacte" : "Empreinte differente : reference ALTEREE");
            }).catch(fail);
        });
        $("vp-newref").addEventListener("submit", function (e) {
            e.preventDefault();
            var body = { libelle: $("vp-nr-lib").value, statut: $("vp-nr-statut").value, note: $("vp-nr-note").value };
            showConfirmToast("Creer une nouvelle reference figee depuis l'etat actuel ? Elle remplacera la reference en vigueur, qui restera conservee telle quelle.",
                { okLabel: "Creer", cancelLabel: "Annuler" }).then(function (ok) {
                if (!ok) return;
                return api("/api/videoprotection/references", body).then(function () {
                    showToast("success", "Reference creee");
                    $("vp-newref").reset();
                    return load();
                });
            }).catch(fail);
        });
    }

    bind();
    load();
})();
