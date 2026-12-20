/* Dossier videoprotection (/videoprotection) : tri des vues, rapprochement
 * 2025, synthese, angles a dessiner, cameras de piste, references.
 * API : videoprotection/routes.py. Aucune camera n'est contactee. */
(function () {
    "use strict";

    var S = { d: null, rapp: null, sel: {}, psel: {}, tab: "tri", byCle: {} };
    var ROLES = window.__vpRoles || [];
    var EDIT = ROLES.indexOf("saisie") >= 0;
    var CHAMPS = ["perimetre", "en_service", "regime", "voie_publique_champ", "emplacement", "entite", "permanence", "enregistrement", "masques"];
    var CHAMP_LIB = { perimetre: "Perimetre", en_service: "En service", regime: "Regime", voie_publique_champ: "Voie publique dans le champ",
        emplacement: "Emplacement", entite: "Entite", permanence: "Permanence", enregistrement: "Enregistrement", masques: "Masques" };
    var ORIG_COURT = { inventaire_2025: "inv. 2025", nom: "nom", site: "site", cockpit: "Cockpit", decision: "decision", saisie: "saisie" };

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
    function quand(s) {
        var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(s || "");
        return m ? m[3] + "/" + m[2] + "/" + m[1] + " " + m[4] + ":" + m[5] : (s || "");
    }
    function nat(a, b) { return String(a).localeCompare(String(b), "fr", { numeric: true, sensitivity: "base" }); }

    function valLib(champ, v) {
        var l = (S.d.listes[champ] || {});
        return l[String(v)] || (v == null ? "" : String(v));
    }
    function valeurs(champ) {
        var l = S.d.listes[champ] || {};
        return Object.keys(l).map(function (k) { return [k, l[k]]; });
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
            renderLock();
            renderTri();
            renderSynth();
            renderAngles();
            renderPiste();
            renderRef();
        }).catch(fail);
    }

    function renderHead() {
        var d = S.d, tp = d.totaux_perimetre || {}, c = tp.circuit || { vues: 0, appareils: 0 }, u = d.campagne ? d.campagne.unite_compte : "vue";
        var autre = function (k, lib) {
            var x = tp[k] || { vues: 0, appareils: 0 };
            return x.vues ? '<span class="vp-tot vp-tot-autre" title="Hors totaux de la campagne circuit">' + lib + " : " + x.vues + " v. / " + x.appareils + " app.</span>" : "";
        };
        $("vp-totaux").innerHTML =
            '<span class="vp-tot is-aco" title="Perimetre circuit (ACO), unite de la campagne : ' + (u === "vue" ? "vue" : "appareil") + '">ACO : ' +
            '<b' + (u === "vue" ? ' class="is-unit"' : "") + ">" + c.vues + "</b> vues &middot; <b" + (u === "appareil" ? ' class="is-unit"' : "") + ">" + c.appareils + "</b> appareils</span>" +
            autre("musee", "musee") + autre("technoparc_attente", "Technoparc en attente") + autre("hors_dossier", "hors dossier") +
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
            el.innerHTML = '<option value="">' + esc(CHAMP_LIB[c]) + " : tout</option>" +
                '<option value="_aq">A qualifier</option><option value="_prop">Propose (a valider)</option><option value="_nonval">Non valide</option>' +
                (c === "regime" ? '<option value="_faible">A confirmer (deduit du site)</option>' : "") +
                '<option value="_val">Valide</option>' +
                valeurs(c).map(function (o) { return '<option value="v:' + esc(o[0]) + '">' + esc(o[1]) + "</option>"; }).join("");
            el.value = cur2;
        });
        var fo = $("vp-f-origine"), curo = fo.value, orig = S.d.listes.origines || {};
        fo.innerHTML = '<option value="">Origine : toutes</option>' + Object.keys(orig).map(function (k) {
            return '<option value="' + esc(k) + '">Proposition issue : ' + esc(orig[k]) + "</option>";
        }).join("");
        fo.value = curo;
        var ac = $("vp-act-champ"), cura = ac.value;
        ac.innerHTML = CHAMPS.map(function (c) { return '<option value="' + c + '">' + esc(CHAMP_LIB[c]) + "</option>"; }).join("");
        if (cura) ac.value = cura;
        fillActionValues();
    }

    function fillActionValues() {
        var c = $("vp-act-champ").value, el = $("vp-act-valeur");
        el.innerHTML = valeurs(c).map(function (o) { return '<option value="' + esc(o[0]) + '">' + esc(o[1]) + "</option>"; }).join("");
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
            if (f === "_faible" && !(ch && ch.etat === "propose" && ch.faible)) return false;
            if (f === "_val" && !(ch && ch.etat === "valide")) return false;
            if (f === "_nonval" && ch && ch.etat === "valide") return false;
            if (f.indexOf("v:") === 0 && !(ch && String(ch.v) === f.slice(2))) return false;
        }
        var o = $("vp-f-origine").value;
        if (o && !CHAMPS.some(function (c) { var ch = v.champs[c]; return ch && ch.etat === "propose" && ch.origine === o; })) return false;
        if ($("vp-f-alerte").value && !v.alerte_nom) return false;
        var p = $("vp-f-presence").value;
        if (p === "aucune" ? v.presence : (p && v.presence !== p)) return false;
        var a = $("vp-f-angle").value;
        if ((a === "oui" && !v.angle) || (a === "non" && v.angle)) return false;
        return true;
    }

    function cellChamp(v, c) {
        var ch = v.champs[c];
        if (!ch && c === "regime" && v.champs.voie_publique_champ && v.champs.voie_publique_champ.v === "a_verifier") {
            return '<td title="Voie publique a verifier : regime non propose"><span class="vp-badge is-weak">a confirmer</span></td>';
        }
        if (!ch) return '<td><span class="vp-aq">a qualifier</span></td>';
        var val = ch.etat === "valide", faible = !val && ch.faible;
        var tip = (val ? "Valide" : faible ? "A confirmer" : "Propose") + (ch.src ? " : " + ch.src : "") + (ch.by ? " (" + ch.by + ")" : "");
        return '<td title="' + esc(tip) + '"><span class="vp-val">' + esc(valLib(c, ch.v)) + '</span> <span class="vp-badge ' +
            (val ? "is-val" : faible ? "is-weak" : "is-prop") + '">' + (val ? "valide" : faible ? "a confirmer" : "propose") + "</span>" +
            (!val && ch.origine ? '<div class="vp-orig">' + esc(ORIG_COURT[ch.origine] || ch.origine) + "</div>" : "") + "</td>";
    }

    function visibleTri() { return S.d.vues.filter(matches); }

    function renderTri() {
        var rows = visibleTri(), html = [];
        rows.forEach(function (v) {
            var flags = (v.cellulaire ? '<span class="vp-flag">4G</span>' : "") +
                (v.hors_seetec ? '<span class="vp-flag is-warn" title="Ajoute a la main dans Cockpit, absent de l\'export SeeTec">hors SeeTec</span>' : "") +
                (v.canal_non_declare ? '<span class="vp-flag is-warn" title="Aucun canal en base : a completer dans la page Cameras">canal non declare</span>' : "") +
                (v.piste ? '<span class="vp-flag is-warn">piste incluse</span>' : "") +
                (v.alerte_nom ? '<span class="vp-flag is-alert" title="Nom evoquant un lieu non ouvert au public : regime a verifier">nom : ' + esc(v.alerte_nom) + "</span>" : "");
            var pres = v.presence === "validee" ? '<span class="vp-badge is-val">' + esc((v.ids_2025 || []).join(", ")) + "</span>"
                : v.presence === "proposee" ? '<span class="vp-badge is-prop" title="Rapprochement propose">' + esc((v.ids_2025 || []).join(", ")) + "</span>"
                    : '<span class="vp-muted">-</span>';
            html.push('<tr data-cle="' + esc(v.cle) + '"' + (S.sel[v.cle] ? ' class="is-sel"' : "") + ">" +
                '<td class="vp-col-chk"><input type="checkbox"' + (S.sel[v.cle] ? " checked" : "") + (EDIT ? "" : " disabled") + "></td>" +
                '<td><div class="vp-vue">' + esc(v.nom) +
                (v.capture && v.uuid ? ' <span class="material-symbols-outlined vp-cap-ico" data-cap="' + esc(v.uuid) + '" data-cap-le="' + esc(v.capture) + '">photo_camera</span>' : "") +
                "</div><div class=\"vp-sub2\">" + esc(v.appareil) + " &middot; canal " + esc(v.canal) + " " + flags + "</div></td>" +
                "<td>" + esc(v.site || "-") + "</td>" +
                "<td>" + (v.ptz ? "PTZ" : "Fixe") + "</td>" +
                CHAMPS.map(function (c) { return cellChamp(v, c); }).join("") +
                "<td>" + pres + "</td>" +
                "<td>" + (v.angle ? '<span class="material-symbols-outlined vp-ok">check</span>' : '<span class="vp-muted">non</span>') + "</td></tr>");
        });
        $("vp-table-tri").tBodies[0].innerHTML = html.join("") || '<tr><td colspan="15" class="vp-empty">Aucune vue pour ces filtres</td></tr>';
        var all = rows.length && rows.every(function (v) { return S.sel[v.cle]; });
        $("vp-chk-all").checked = !!all;
        $("vp-chk-all").disabled = !EDIT;
        $("vp-table-tri").classList.toggle("is-edit", !!EDIT);
        $("vp-sub").dataset.count = rows.length;
        updateBar(rows.length);
    }

    // Met a jour cases, surlignage et barre d'actions sans reconstruire le tableau
    // (le defilement reste en place).
    function majSelTri() {
        var rows = $("vp-table-tri").tBodies[0].rows, tous = rows.length > 0;
        for (var i = 0; i < rows.length; i++) {
            var tr = rows[i], cle = tr.dataset.cle;
            if (!cle) { tous = false; continue; }
            var on = !!S.sel[cle], c = tr.querySelector("td.vp-col-chk input");
            tr.classList.toggle("is-sel", on);
            if (c) c.checked = on;
            if (!on) tous = false;
        }
        $("vp-chk-all").checked = tous;
        updateBar(Number($("vp-sub").dataset.count || 0));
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
        body.site = $("vp-f-site").value;   // exige pour valider en lot un regime "a confirmer"
        return showConfirmToast(msg.replace("{n}", uuids.length), { okLabel: "Appliquer", cancelLabel: "Annuler" }).then(function (ok) {
            if (!ok) return;
            return api("/api/videoprotection/vues/lot", body).then(function (r) {
                showToast("success", r.modifiees + " vue(s) modifiee(s)");
                if (r.regimes_ignores) {
                    showToast("warning", r.regimes_ignores + " regime(s) \"ouvert au public\" a confirmer NON valides : filtrez d'abord par site (toutes les vues selectionnees dans ce site).", 9000);
                }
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
            return '<tr data-id="' + esc(l.id) + '"><td>' + esc(l.numero || l.ligne) + "</td><td>" + esc(l.nom_2025) +
                (l.anomalie ? '<div class="vp-sub2 is-warn">' + esc(l.anomalie) + "</div>" : "") + "</td><td>" + esc(l.type_2025) +
                "</td><td>" + vue + "</td><td>" + esc(l.statut) + "</td><td>" + (l.ecart_m != null ? Math.round(l.ecart_m) + " m" : "-") +
                "</td><td>" + esc(l.source) + (l.repere_2026 ? " (" + esc(l.repere_2026) + ")" : "") + "</td><td>" + d + "</td></tr>";
        }).join("") || '<tr><td colspan="8" class="vp-empty">Aucune ligne</td></tr>';
    }

    // ------------------------------------------------------------ synthese
    // ------------------------------------------------------------ classement par secteur
    function loadClassement() {
        api("/api/videoprotection/classement").then(function (d) {
            S.cl = d;
            var sel = $("vp-cl-secteur");
            if (!S.clSect || !d.secteurs.some(function (s) { return s.id === S.clSect; })) S.clSect = d.secteurs.length ? d.secteurs[0].id : "";
            sel.innerHTML = d.secteurs.map(function (s) {
                return '<option value="' + esc(s.id) + '">' + esc(s.nom) + " (" + s.doutes + " a classer, " + s.propositions + " proposees)</option>";
            }).join("");
            sel.value = S.clSect;
            renderClassement();
        }).catch(fail);
    }

    function carteClassement(v) {
        var img = v.capture ? '<img class="vp-cl-img" loading="lazy" alt="" src="/api/videoprotection/vues/' + encodeURIComponent(v.uuid) + '/capture">'
            : '<div class="vp-cl-noimg">Aucune capture enregistree</div>';
        var vpc = v.voie_publique_champ && v.voie_publique_champ.v ? '<div title="' + esc(v.voie_publique_champ.src) + '">Voie publique dans le champ : ' +
            esc(v.voie_publique_champ.lib) + (v.voie_publique_champ.etat === "valide" ? "" : ", a verifier") + "</div>" : "";
        var bas = v.proposition
            ? "<label>" + (EDIT ? '<input type="checkbox" data-uuid="' + esc(v.uuid) + '" checked>' : "") +
              '<span class="vp-badge is-weak" title="' + esc(v.proposition.src) + '">' + esc(v.proposition.lib) + ", a confirmer</span></label>"
            : '<div class="vp-cl-motif">A classer : ' + esc(v.doute || "aucune proposition") + "</div>";
        return '<div class="vp-cl-carte' + (v.proposition ? "" : " is-doute") + '">' + img + '<div class="vp-cl-corps"><div class="vp-cl-nom">' +
            esc(v.appareil) + "</div><div>" + esc(v.nom) + " (canal " + esc(v.canal) + ")</div>" + vpc + bas + "</div></div>";
    }

    function renderClassement() {
        var s = (S.cl && S.cl.secteurs || []).filter(function (x) { return x.id === S.clSect; })[0];
        if (!s) { $("vp-cl-liste").innerHTML = '<div class="vp-empty">Aucune vue a classer</div>'; $("vp-cl-valider").hidden = true; return; }
        var doutes = s.vues.filter(function (v) { return !v.proposition; }), props = s.vues.filter(function (v) { return v.proposition; });
        $("vp-cl-liste").innerHTML =
            (doutes.length ? '<div class="vp-cl-sep">Cas douteux, a classer un par un (' + doutes.length + ")</div>" + doutes.map(carteClassement).join("") : "") +
            (props.length ? '<div class="vp-cl-sep">Propositions a confirmer (' + props.length + ")</div>" + props.map(carteClassement).join("") : "") ||
            '<div class="vp-empty">Aucune vue a classer dans ce secteur</div>';
        $("vp-cl-valider").hidden = !EDIT || !props.length;
        compterClassement();
    }

    function compterClassement() {
        var n = document.querySelectorAll('#vp-cl-liste input[data-uuid]:checked').length;
        $("vp-cl-count").textContent = n + " proposition(s) cochee(s)";
        $("vp-cl-valider").disabled = !n;
    }

    function validerClassement() {
        var uuids = Array.prototype.map.call(document.querySelectorAll('#vp-cl-liste input[data-uuid]:checked'), function (i) { return i.dataset.uuid; });
        if (!uuids.length) return;
        showConfirmToast("Valider l'emplacement propose de " + uuids.length + " vue(s) de ce secteur ? Les cas douteux et les vues decochees ne sont pas touches.", { okLabel: "Valider", cancelLabel: "Annuler" }).then(function (ok) {
            if (!ok) return;
            return api("/api/videoprotection/classement/valider", { secteur: S.clSect, uuids: uuids }).then(function (r) {
                showToast("success", r.validees + " vue(s) validee(s)" + (r.refusees ? ", " + r.refusees + " refusee(s)" : ""));
                loadClassement();
                load();
            });
        }).catch(fail);
    }
    function renderComparaison() {
        var c = S.d.comparaison || {}, box = $("vp-comparaison");
        if (!box) {
            box = document.createElement("div");
            box.id = "vp-comparaison";
            box.className = "vp-comparaison";
            $("vp-table-synth").parentNode.insertBefore(box, $("vp-table-synth"));
        }
        var dp = c.declaration_precedente || {}, ar = c.arrete || {}, mv = c.module_valide || {},
            mp = (c.module_propose || {}).provisoires || {}, mq = (c.module_propose || {}).manques || {};
        var n = function (x) { return x == null ? "-" : esc(x); };
        var lignes = [["interieures", "Interieures"], ["exterieures", "Exterieures"], ["voie_publique", "Voyant la voie publique"], ["total", "Total"]];
        box.innerHTML = '<h3 class="vp-h3">Nombres de cameras : declaration precedente, arrete et module</h3>' +
            '<table class="vp-table vp-table-compact"><thead><tr><th>Categorie</th><th class="num">Cerfa' + (dp.date ? " du " + esc(frDate(dp.date)) : "") +
            '</th><th class="num">Arrete' + (c.arrete_numero ? " n. " + esc(c.arrete_numero) : "") +
            '</th><th class="num">Module, valeurs validees</th><th class="num">Module, propositions comprises</th></tr></thead><tbody>' +
            lignes.map(function (l) {
                return "<tr" + (l[0] === "total" ? ' class="vp-tot-aco-row"' : "") + "><td>" + l[1] + '</td><td class="num">' + n(dp[l[0]]) +
                    '</td><td class="num">' + n(ar[l[0]]) + '</td><td class="num">' + n(mv[l[0]]) + '</td><td class="num">' + n(mp[l[0]]) + "</td></tr>";
            }).join("") + "</tbody></table>" +
            '<div class="vp-sub2">Comparaison seulement : le Cerfa ne reprend que les valeurs validees, une fois toutes les vues classees.' +
            (mq.categorie ? " Encore a classer (propositions comprises) : " + mq.categorie + " camera(s)." : "") + "</div>";
    }

    function renderSynth() {
        renderEvol();
        renderComparaison();
        var t = S.d.tableau, tb = $("vp-table-synth");
        tb.tBodies[0].innerHTML = t.map(function (r) {
            return '<tr class="vp-per-' + esc(r.perimetre) + '"><td>' + esc(r.perimetre_lib) + "</td><td>" + esc(r.site) + "</td><td>" + esc(r.type) + "</td><td>" + esc(r.cockpit) + "</td><td>" + esc(r.inventaire_2025) +
                '</td><td class="num">' + r.vues + '</td><td class="num">' + r.appareils + "</td></tr>";
        }).join("");
        var tp = S.d.totaux_perimetre || {}, lib = S.d.listes.perimetre || {};
        tb.tFoot.innerHTML = Object.keys(lib).map(function (k) {
            var x = tp[k] || { vues: 0, appareils: 0 };
            return "<tr" + (k === "circuit" ? ' class="vp-tot-aco-row"' : "") + '><td colspan="5">' + (k === "circuit" ? "Total de la campagne : " : "Hors campagne circuit : ") + esc(lib[k]) +
                '</td><td class="num">' + x.vues + '</td><td class="num">' + x.appareils + "</td></tr>";
        }).join("") +
            '<tr><td colspan="5">Toutes les vues hors piste (le perimetre propose compte tant qu\'il n\'est pas valide)</td><td class="num">' + S.d.totaux.vues + '</td><td class="num">' + S.d.totaux.appareils + "</td></tr>" +
            '<tr class="vp-muted"><td colspan="5">Cameras de piste exclues (non interrogees)</td><td class="num">' +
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
                "</select></label><div class=\"vp-sub2\">Les deux totaux restent toujours affiches. Saisie : onglet Campagne ; controles et Cerfa : onglet Controles.</div>";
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

    // ------------------------------------------------------------ evolutions (synthese)
    function renderEvol() {
        var ev = S.d.evolutions, a = S.d.autorisation || {}, t = a.totaux || {}, u = S.d.campagne ? S.d.campagne.unite_compte : "vue";
        var ordre = ["inchangee", "modifiee", "remplacee", "ajoutee", "retiree", "a_reposer", "a_decider"], tot = { l: 0, a: 0, v: 0 };
        var num = function (n) { return n ? String(n) : '<span class="vp-muted">-</span>'; };
        $("vp-table-evol").tBodies[0].innerHTML = ordre.map(function (k) {
            var x = ev.lignes[k];
            tot.l += x.lignes_2025; tot.a += x.appareils; tot.v += x.vues;
            return '<tr class="vp-ev-' + k + '"><td>' + esc(ev.libelles[k]) + '</td><td class="num"><span class="vp-muted">-</span></td><td class="num">' +
                num(x.lignes_2025) + '</td><td class="num">' + num(x.appareils) + '</td><td class="num">' + num(x.vues) + "</td></tr>";
        }).join("");
        var h = ev.lignes.hors_campagne;
        $("vp-table-evol").tFoot.innerHTML =
            '<tr class="vp-tot-aco-row"><td>Total de la campagne circuit (unite retenue : ' + (u === "appareil" ? "l'appareil" : "la vue") + ')</td><td class="num">' +
            (t.total != null ? t.total : "?") + '</td><td class="num">' + tot.l + '</td><td class="num' + (u === "appareil" ? " is-unit" : "") + '">' + tot.a +
            '</td><td class="num' + (u === "vue" ? " is-unit" : "") + '">' + tot.v + "</td></tr>" +
            (ev.remplacement_prevu.appareils ? '<tr class="vp-muted"><td>dont remplacement prevu, non termine (a confirmer, compte en inchange)</td><td></td><td></td><td class="num">' +
                ev.remplacement_prevu.appareils + '</td><td class="num">' + ev.remplacement_prevu.vues + "</td></tr>" : "") +
            '<tr class="vp-muted"><td>' + esc(ev.libelles.hors_campagne) + '</td><td></td><td class="num">' + h.lignes_2025 + "</td><td></td><td></td></tr>";
        $("vp-evol-hint").innerHTML = "Autorise : " + (t.total != null ? t.total + " cameras (" + t.interieures + " interieures, " + t.exterieures + " exterieures, " +
            t.voie_publique + " voie publique), arrete " + esc(a.numero || "") + ", a confirmer" : "inconnu") +
            ". L'arrete fixe des nombres, pas une liste : il n'a pas de detail par statut. Les rapprochements et decisions <b>proposes</b> comptent tant qu'ils ne sont pas rejetes." +
            " <b>Inchangee</b> : une ligne 2025 pour un appareil, meme type, meme position a 20 m pres, meme regime ; sinon <b>modifiee</b> avec son motif. " +
            "Chaque ligne 2025 a un statut et un seul : " + ev.total_lignes + " lignes (doublons d'identifiant numerotes a part).";
        $("vp-evol-motifs").innerHTML = "<span class=\"vp-sub2\">Motifs des modifiees :</span> " + Object.keys(ev.motifs_lib).map(function (k) {
            return '<span class="vp-chip">' + esc(ev.motifs_lib[k]) + " <b>" + (ev.motifs[k] || 0) + "</b></span>";
        }).join(" ");
        var sel = $("vp-ev-statut"), cur = sel.value;
        sel.innerHTML = '<option value="">Tous les statuts</option>' + ordre.map(function (k) {
            return '<option value="' + k + '"' + (k === cur ? " selected" : "") + ">" + esc(ev.libelles[k]) + "</option>";
        }).join("");
        renderEvolDetail();
    }

    function renderEvolDetail() {
        var ev = S.d.evolutions, f = $("vp-ev-statut").value;
        var cams = ev.cameras.filter(function (c) { return !f || c.statut === f; });
        var lig = ev.detail_lignes.filter(function (l) { return !f || l.statut === f; });
        $("vp-ev-count").textContent = cams.length + " camera(s), " + lig.length + " ligne(s) 2025";
        $("vp-table-evcam").tBodies[0].innerHTML = cams.map(function (c) {
            return "<tr><td>" + esc(ev.libelles[c.statut] || c.statut) + "</td><td>" + esc(c.appareil) + (c.nom && c.nom !== c.appareil ? '<div class="vp-sub2">' + esc(c.nom) + "</div>" : "") +
                "</td><td>" + esc(c.site || "-") + "</td><td>" + esc(quand(c.cree_le) || "-") + "</td><td>" +
                (c.motifs || []).map(function (m) { return esc(ev.motifs_lib[m] || m); }).join(", ") + "</td><td>" +
                (c.lignes.length ? c.lignes.map(function (l) { return "n. " + esc(l.numero) + " " + esc(l.nom_2025); }).join("<br>") : '<span class="vp-muted">-</span>') + "</td></tr>";
        }).join("") || '<tr><td colspan="6" class="vp-empty">Aucune</td></tr>';
        $("vp-table-evlig").tBodies[0].innerHTML = lig.map(function (l) {
            return "<tr><td>" + esc(l.numero) + "</td><td>" + esc(l.nom_2025) + "</td><td>" + esc(ev.libelles[l.statut] || l.statut) + "</td></tr>";
        }).join("") || '<tr><td colspan="3" class="vp-empty">Aucune</td></tr>';
    }

    // ------------------------------------------------------------ decisions (comptes)
    function renderDecisions() {
        var c = S.comptes, ft = $("vp-dec-type").value, fe = $("vp-dec-etat").value;
        var rows = c.decisions.filter(function (x) {
            return (!ft || x.type === ft || (ft === "unitaire" && x.unitaire)) && (!fe || x.etat === fe);
        });
        var attente = c.decisions.filter(function (x) { return x.etat === "propose"; }).length;
        $("vp-dec-count").textContent = rows.length + " affichee(s), " + attente + " a valider sur " + c.decisions.length;
        var TYPE = { exclusion: "Exclusion", remplacement: "Remplacement", remplacement_libre: "Remplacement (devis)" };
        $("vp-table-dec").tBodies[0].innerHTML = rows.map(function (x) {
            var quoi = x.type === "exclusion" ? "Hors dossier : " + esc(x.motif)
                : x.type === "remplacement" ? esc(x.travaux_lib) + (x.date ? " le " + esc(frDate(x.date)) : "") + " ; masques a refaire, capture masquee exigee"
                    : "Non rapproche : " + esc(x.devis);
            var k = x.cockpit;
            var base = !k ? '<span class="vp-muted">absent de la base</span>'
                : (k.actif ? '<span class="vp-badge is-weak">actif</span>' : '<span class="vp-badge">inactif</span>') +
                " " + k.canaux_actifs + "/" + k.canaux + " canal(aux) actif(s)" + '<div class="vp-sub2">' + esc(k.modele || "") + (k.site ? " &middot; " + esc(k.site) : "") +
                (k.maj_le ? "<br>modifie le " + esc(quand(k.maj_le)) : "") + "</div>";
            return '<tr data-id="' + esc(x.id) + '"' + (x.motif_requis ? ' data-motif="1"' : "") + "><td>" + TYPE[x.type] +
                (x.unitaire ? '<div><span class="vp-badge is-weak">a confirmer une par une</span></div>' : "") + "</td><td>" + esc(x.appareil || x.devis || "-") + "</td><td>" + quoi +
                (x.note ? '<div class="vp-sub2">' + esc(x.note) + "</div>" : "") +
                (x.motif_saisi ? '<div class="vp-sub2">Motif saisi : ' + esc(x.motif_saisi) + "</div>" : "") +
                (x.rejet_motif ? '<div class="vp-sub2 is-warn">Retiree : ' + esc(x.rejet_motif) + "</div>" : "") +
                (x.motif_requis && x.etat === "propose" ? '<div class="vp-sub2 is-warn">Appareil actif en base : motif a saisir pour valider</div>' : "") + "</td><td>" +
                (x.lignes.length ? x.lignes.map(function (l) { return "n. " + esc(l.numero || l.ligne) + " " + esc(l.nom_2025); }).join("<br>") : '<span class="vp-muted">-</span>') +
                "</td><td>" + base + '</td><td class="vp-sub2">' + esc(x.source) + "</td><td>" + etatDecision(x) + "</td></tr>";
        }).join("") || '<tr><td colspan="7" class="vp-empty">Aucune decision</td></tr>';
    }

    function etatDecision(x) {
        var b = x.etat === "valide" ? '<span class="vp-badge is-val" title="' + esc(x.par) + '">validee</span>'
            : x.etat === "rejete" ? '<span class="vp-badge is-rej" title="' + esc(x.par) + '">rejetee</span>'
                : '<span class="vp-badge is-prop">proposee</span>';
        if (!EDIT) return b;
        return b + " " + (x.etat === "propose"
            ? '<button class="vp-mini is-ok" data-decision="valider" type="button">valider</button> <button class="vp-mini is-ko" data-decision="rejeter" type="button">rejeter</button>'
            : '<button class="vp-mini" data-decision="annuler" type="button">annuler</button>');
    }

    function decider(id, action, motifRequis) {
        if (action === "valider" && motifRequis) {
            return showPromptToast("Appareil actif en base : motif de l'exclusion (8 caracteres au moins)", { okLabel: "Valider", cancelLabel: "Annuler" }).then(function (m) {
                if (m == null) return;
                if (String(m).trim().length < 8) { showToast("error", "Motif trop court"); return; }
                return deciderEnvoi(id, action, String(m).trim());
            });
        }
        return deciderEnvoi(id, action);
    }

    function deciderEnvoi(id, action, motif) {
        var body = { action: action };
        if (motif) body.motif = motif;
        return api("/api/videoprotection/decisions/" + encodeURIComponent(id), body).then(function () {
            showToast("success", action === "valider" ? "Decision validee" : action === "rejeter" ? "Decision rejetee" : "Decision remise en proposition");
            return Promise.all([loadComptes(), load()]);
        }).catch(fail);
    }

    // ------------------------------------------------------------ comptes
    function loadComptes() {
        return api("/api/videoprotection/comptes").then(function (c) { S.comptes = c; renderComptes(); }).catch(fail);
    }

    function renderComptes() {
        var c = S.comptes;
        if (!c) return;
        var e = c.explication;
        $("vp-c-expl").textContent = "Dossier des cameras (vues actives hors piste : appareil et canal actifs) : " + e.base.vues + " vues sur " +
            e.base.appareils + " appareils. Tri du module (toutes les vues hors piste) : " + e.total.vues + " vues sur " + e.total.appareils +
            " appareils. Ecart de " + (e.total.vues - e.base.vues) + " vues, detaille ligne a ligne :";
        $("vp-table-ecarts").tBodies[0].innerHTML = e.ecarts.map(function (x, i) {
            return "<tr><td>" + (i + 1) + '</td><td><div class="vp-vue">' + esc(x.nom) + '</div><div class="vp-sub2">' + esc(x.appareil) +
                " &middot; canal " + esc(x.canal) + "</div></td><td>" + esc(x.site || "-") + "</td><td>" + esc(x.motif) + "</td></tr>";
        }).join("") || '<tr><td colspan="4" class="vp-empty">Aucun ecart</td></tr>';
        var opts = function (cur) {
            return '<option value="">A decider</option>' + Object.keys(c.sorts).map(function (k) {
                return '<option value="' + k + '"' + (k === cur ? " selected" : "") + ">" + esc(c.sorts[k]) + "</option>";
            }).join("");
        };
        renderDecisions();
        $("vp-table-sans").tBodies[0].innerHTML = c.sans_correspondance.map(function (l) {
            var p = l.propose, prop = "";
            if (p && !l.sort) {
                prop = '<div class="vp-prop-sort" data-pid="' + esc(p.id) + '"><span class="vp-badge ' + (p.etat === "rejete" ? "is-rej" : "is-prop") + '">' +
                    (p.etat === "rejete" ? "proposition rejetee" : "propose") + "</span> " + esc(c.sorts[p.v] || p.v) + (p.ref ? " : " + esc(p.ref) : "") +
                    (p.note ? '<div class="vp-sub2">' + esc(p.note) + "</div>" : "") + '<div class="vp-sub2">' + esc(p.source) + "</div>" +
                    (EDIT && p.etat === "propose" ? '<button class="vp-mini is-ok" data-decision="valider" type="button">valider</button> <button class="vp-mini is-ko" data-decision="rejeter" type="button">rejeter</button>' : "") + "</div>";
            }
            return '<tr data-id="' + esc(l.id) + '"><td>' + esc(l.numero || l.ligne) + "</td><td>" + esc(l.nom_2025) +
                (l.a_decider_note ? '<div class="vp-sub2 is-warn">' + esc(l.a_decider_note) + "</div>" : "") +
                (l.rejete ? ' <span class="vp-badge is-rej">proposition rejetee</span>' : "") +
                (l.remplacee_par ? '<div class="vp-sub2">Remplacee par ' + esc(l.remplacee_par) + "</div>" : "") +
                (l.anomalie ? '<div class="vp-sub2 is-warn">' + esc(l.anomalie) + "</div>" : "") + "</td><td>" + esc(l.type_2025) +
                "</td><td>" + esc(l.commentaire || "-") + '</td><td class="vp-sort">' + prop +
                '<select' + (EDIT ? "" : " disabled") + ">" + opts(l.sort) + "</select> " +
                '<input type="text" maxlength="300" placeholder="Note" value="' + esc(l.sort_note) + '"' + (EDIT ? "" : " disabled") + ">" +
                (EDIT ? ' <button class="vp-mini" type="button" data-sort="1">enregistrer</button>' : "") +
                (l.sort_par ? '<div class="vp-sub2">' + esc(l.sort_par) + "</div>" : "") + "</td></tr>";
        }).join("") || '<tr><td colspan="5" class="vp-empty">Aucune</td></tr>';
        var bloc = function (titre, rows, cle) {
            return "<p class=\"vp-hint\"><b>" + titre + " : " + rows.length + "</b></p>" + (rows.length ? "<ul class=\"vp-list\">" + rows.map(function (r) {
                return "<li>" + esc(r[cle]) + " : " + r.lignes.map(function (l) { return "n. " + l.ligne + " (" + esc(l.nom_2025) + ")"; }).join(", ") + "</li>";
            }).join("") + "</ul>" : "");
        };
        $("vp-c-doublons").innerHTML = bloc("Meme vue", c.meme_vue, "vue") +
            bloc("Meme appareil, vues differentes (a verifier : multi-capteurs ou doublon)", c.meme_appareil, "appareil");
    }

    // ------------------------------------------------------------ campagne (17 rubriques)
    var ETAT_CLS = { a_confirmer: "is-weak", confirme: "is-val", a_fournir: "is-rej", calcule: "is-val" };
    var PENDING = "vp_pending_champs";

    function loadCamp() {
        return api("/api/videoprotection/campagne").then(function (c) {
            S.camp = c;
            if (!S.rub || !c.rubriques.some(function (r) { return r.id === S.rub; })) S.rub = c.rubriques[0].id;
            renderCampNav();
            renderRub();
            rejouerAttente();
        }).catch(fail);
    }

    function rubrique(id) { return S.camp.rubriques.filter(function (r) { return r.id === id; })[0]; }

    function renderCampNav() {
        var c = S.camp;
        $("vp-prog-fill").style.width = c.pourcentage + "%";
        $("vp-prog-txt").textContent = c.pourcentage + " % confirme";
        $("vp-rub-list").innerHTML = c.rubriques.map(function (r) {
            var a = c.avancement[r.id] || { total: 0, faits: 0 }, liste = r.liste ? " +" : "";
            var fin = a.total && a.faits === a.total;
            return '<li class="' + (r.id === S.rub ? "is-on" : "") + '" data-rub="' + r.id + '"><span>' + esc(r.titre) + "</span>" +
                '<span class="vp-rub-n' + (fin ? " is-ok" : "") + '">' + (a.total ? a.faits + "/" + a.total : "") + liste + "</span></li>";
        }).join("");
    }

    function champHtml(c) {
        var id = "vp-c-" + c.chemin.replace(/\./g, "-"), v = c.valeur, dis = EDIT ? "" : " disabled", input;
        if (c.type === "l") input = '<textarea id="' + id + '" rows="3"' + dis + ">" + esc(v || "") + "</textarea>";
        else if (c.type === "e") input = '<input type="number" id="' + id + '" value="' + esc(v == null ? "" : v) + '"' +
            (c.min != null ? ' min="' + c.min + '"' : "") + (c.max != null ? ' max="' + c.max + '"' : "") + dis + ">";
        else if (c.type === "d") input = '<input type="date" id="' + id + '" value="' + esc(v || "") + '"' + dis + ">";
        else if (c.type === "b") input = '<select id="' + id + '"' + dis + '><option value="inconnu"' + (v == null ? " selected" : "") + ">Non renseigne</option>" +
            '<option value="oui"' + (v === true ? " selected" : "") + ">Oui</option><option value=\"non\"" + (v === false ? " selected" : "") + ">Non</option></select>";
        else if (c.type === "c") input = '<select id="' + id + '"' + dis + '><option value="">-</option>' + Object.keys(c.options).map(function (k) {
            return '<option value="' + esc(k) + '"' + (k === v ? " selected" : "") + ">" + esc(c.options[k]) + "</option>";
        }).join("") + "</select>";
        else if (c.type === "f") input = '<div class="vp-fin" id="' + id + '">' + Object.keys(S.camp.finalites).map(function (k) {
            var f = S.camp.finalites[k];
            return '<label class="' + (f.personne_privee ? "" : "is-off") + '"><input type="checkbox" value="' + esc(k) + '"' +
                ((v || []).indexOf(k) >= 0 ? " checked" : "") + dis + "> " + esc(f.libelle) +
                (f.personne_privee ? "" : ' <span class="vp-sub2">(non ouverte a une personne privee)</span>') + "</label>";
        }).join("") + "</div>";
        else input = '<input type="text" id="' + id + '" value="' + esc(v || "") + '"' + dis + ">";
        return '<div class="vp-field' + (c.type === "l" || c.type === "f" ? " is-wide" : "") + '" data-chemin="' + esc(c.chemin) + '">' +
            '<label for="' + id + '">' + esc(c.libelle) + ' <span class="vp-badge ' + ETAT_CLS[c.etat] + '">' + esc(S.camp.etats_lib[c.etat]) + "</span>" +
            (EDIT && c.etat === "a_confirmer" ? ' <button class="vp-mini is-ok" type="button" data-confirmer="1">confirmer</button>' : "") + "</label>" + input +
            (c.aide ? '<div class="vp-sub2">' + esc(c.aide) + "</div>" : "") +
            (c.provenance ? '<div class="vp-prov" title="Provenance (jamais reprise dans les documents)">' + esc(c.provenance) + "</div>" : "") + "</div>";
    }

    function renderRub() {
        var r = rubrique(S.rub);
        $("vp-rub-titre").textContent = r.titre;
        $("vp-rub-ref").textContent = [r.cerfa ? "Cerfa 13806*04, rubrique " + r.cerfa : "", r.ref ? "Fondement : " + r.ref : ""].filter(Boolean).join(" - ");
        $("vp-rub-note").textContent = r.note || "";
        $("vp-rub-note").hidden = !r.note;
        $("vp-rub-ok").hidden = !EDIT;
        $("vp-rub-form").innerHTML = r.champs.map(champHtml).join("");
        var l = $("vp-rub-liste");
        l.innerHTML = r.id === "localisation" ? nombresHtml() : r.liste === "personnes" ? personnesHtml()
            : r.liste === "epreuves" ? epreuvesHtml() : r.liste === "documents" ? documentsHtml() : "";
    }

    function nombresHtml() {
        var n = S.d && S.d.nombres;
        if (!n) return "";
        var p = n.provisoires, m = n.manques;
        return '<div class="vp-card"><b>Rubrique 4-1, calculee (' + (n.unite === "appareil" ? "1 appareil = 1 camera" : "1 vue = 1 camera") + ")</b>" +
            "<div>" + (n.complet ? "Nombres complets : " : "Valeurs validees a ce jour (incomplet) : ") + p.interieures + " interieures, " + p.exterieures +
            " exterieures, " + p.voie_publique + " voie publique, total " + p.total + "</div>" +
            (n.complet ? "" : '<div class="vp-sub2 is-warn">Manquent : perimetre valide pour ' + m.perimetre + " vue(s), en service pour " + m.en_service +
                ", categorie pour " + m.categorie + ' (onglet Tri des vues). Le Cerfa a deposer reste bloque.</div>') + "</div>";
    }

    function dateFr(s) {
        if (!s) return '<span class="vp-muted">-</span>';
        var d = new Date(s + "T12:00:00");
        return isNaN(d) ? esc(s) : d.toLocaleDateString("fr-FR", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });
    }

    function personnesHtml() {
        var ps = S.camp.personnes, nom = ps.filter(function (p) { return p.type === "nominative"; });
        var rappels = ps.filter(function (p) { return p.type === "a_nommer"; });
        var droits = function (p) { return [p.direct ? "direct" : "", p.enregistrements ? "relecture" : "", p.export ? "export" : ""].filter(Boolean).join(", ") || "-"; };
        return '<h3 class="vp-h3">Habilitations nominatives</h3>' +
            (S.camp.personnes_provenance ? '<div class="vp-prov">' + esc(S.camp.personnes_provenance) + "</div>" : "") +
            '<div class="vp-table-wrap vp-auto"><table class="vp-table" id="vp-t-pers"><thead><tr><th>#</th><th>Nom</th><th>Fonction</th><th>Employeur</th><th>Droits</th><th>Habilitation</th><th>Formation</th><th>Carte pro.</th><th>Etat</th><th></th></tr></thead><tbody>' +
            nom.map(function (p, i) {
                var ret = p.etat === "retiree";
                return '<tr data-pid="' + esc(p.id) + '"' + (ret ? ' class="vp-muted"' : "") + "><td>" + (i + 1) + (i < 4 && !ret ? ' <span class="vp-sub2" title="Figure sur le Cerfa">Cerfa</span>' : "") +
                    "</td><td><b>" + esc(p.nom) + "</b> " + esc(p.prenom) + "</td><td>" + esc(p.fonction) + (p.note ? '<div class="vp-sub2">' + esc(p.note) + "</div>" : "") +
                    "</td><td>" + esc(p.employeur) + "</td><td>" + droits(p) + "</td><td>" + esc(frDate(p.date_habilitation)) + "</td><td>" + esc(frDate(p.date_formation)) +
                    "</td><td>" + esc(p.carte_professionnelle || "-") + (p.carte_echeance ? '<div class="vp-sub2">echeance ' + esc(frDate(p.carte_echeance)) + "</div>" : "") +
                    '</td><td><span class="vp-badge ' + (ret ? "is-rej" : ETAT_CLS[p.etat] || "is-prop") + '">' + esc(ret ? "retiree" : (S.camp.etats_lib[p.etat] || p.etat)) + "</span></td><td>" +
                    (EDIT ? (ret ? '<button class="vp-mini" data-pact="retablir" type="button">retablir</button>'
                        : '<button class="vp-mini" data-pedit="1" type="button">modifier</button> <button class="vp-mini" data-pact="monter" type="button" title="Monter">&#8593;</button>' +
                        '<button class="vp-mini" data-pact="descendre" type="button" title="Descendre">&#8595;</button> <button class="vp-mini is-ko" data-pact="retirer" type="button" title="Fin d\'habilitation : la ligne reste, marquee retiree">fin</button>') +
                        ' <button class="vp-mini is-ko" data-pact="supprimer" type="button" title="Supprimer de la liste (erreur de saisie, personne en trop)"><span class="material-symbols-outlined" style="font-size:14px;vertical-align:middle">delete</span></button>' : "") + "</td></tr>";
            }).join("") + "</tbody></table></div>" +
            (EDIT ? '<button class="vp-btn" type="button" id="vp-pers-add"><span class="material-symbols-outlined">person_add</span>Ajouter une personne</button>' : "") +
            (rappels.length ? '<h3 class="vp-h3">A nommer (rappels, pas des habilitations)</h3><ul class="vp-list">' + rappels.map(function (p) {
                return '<li data-employeur="' + esc(p.employeur) + '" data-fonction="' + esc(p.fonction) + '"><b>' + esc(p.employeur) + "</b> : " + esc(p.fonction) +
                    (p.note ? " (" + esc(p.note) + ")" : "") + (EDIT ? ' <button class="vp-mini" type="button" data-nommer="1">nommer une personne</button>' : "") + "</li>";
            }).join("") + "</ul>" : "");
    }

    function epreuvesHtml() {
        return '<h3 class="vp-h3">Epreuves de l\'annee et periodes de demasquage</h3><div class="vp-table-wrap vp-auto"><table class="vp-table" id="vp-t-epr"><thead><tr><th>Epreuve</th><th>Debut</th><th>Fin</th><th>Demasquage</th><th>Etat</th><th></th></tr></thead><tbody>' +
            S.camp.epreuves.map(function (e) {
                var ret = e.etat === "retiree";
                return '<tr data-eid="' + esc(e.id) + '"' + (ret ? ' class="vp-muted"' : "") + "><td><b>" + esc(e.nom) + "</b>" +
                    (e.provenance ? '<div class="vp-prov">' + esc(e.provenance) + "</div>" : "") +
                    e.bloquants.concat(e.avertissements).map(function (x) { return '<div class="vp-sub2 is-warn">' + esc(x) + "</div>"; }).join("") +
                    "</td><td>" + dateFr(e.debut) + "</td><td>" + dateFr(e.fin) + "</td><td>" +
                    (e.debut_demasquage ? dateFr(e.debut_demasquage) + " au " + dateFr(e.fin_demasquage) : '<span class="vp-muted">aucun</span>') +
                    '</td><td><span class="vp-badge ' + (ret ? "is-rej" : ETAT_CLS[e.etat] || "is-prop") + '">' + esc(ret ? "retiree" : (S.camp.etats_lib[e.etat] || e.etat)) + "</span></td><td>" +
                    (EDIT ? (ret ? '<button class="vp-mini" data-eact="retablir" type="button">retablir</button>'
                        : '<button class="vp-mini" data-eedit="1" type="button">modifier</button> <button class="vp-mini is-ko" data-eact="retirer" type="button">retirer</button>') : "") + "</td></tr>";
            }).join("") + "</tbody></table></div>" +
            (EDIT ? '<button class="vp-btn" type="button" id="vp-epr-add"><span class="material-symbols-outlined">event</span>Ajouter une epreuve</button>' : "");
    }

    function documentsHtml() {
        var rubs = S.camp.rubriques;
        return '<h3 class="vp-h3">Pieces jointes</h3><p class="vp-hint">PDF, PNG ou JPEG, 20 Mo au plus. Rangees hors du site public, chaque consultation est journalisee.</p>' +
            (EDIT ? '<form class="vp-filters" id="vp-doc-form"><input type="file" id="vp-doc-file" accept=".pdf,.png,.jpg,.jpeg" required><select id="vp-doc-rub">' +
                rubs.map(function (r) { return '<option value="' + r.id + '"' + (r.id === "pieces" ? " selected" : "") + ">" + esc(r.titre) + "</option>"; }).join("") +
                '</select><button class="vp-btn vp-btn-primary" type="submit">Deposer</button></form>' : "") +
            '<div class="vp-table-wrap vp-auto"><table class="vp-table" id="vp-t-doc"><thead><tr><th>Piece</th><th>Rubrique</th><th>Taille</th><th>Deposee</th><th></th></tr></thead><tbody>' +
            S.camp.documents.map(function (x) {
                var r = rubrique(x.rubrique);
                return '<tr data-did="' + esc(x.id) + '"' + (x.etat === "retiree" ? ' class="vp-muted"' : "") + '><td><a href="/api/videoprotection/documents/' + encodeURIComponent(x.id) + '">' + esc(x.nom) + "</a></td><td>" +
                    esc(r ? r.titre : x.rubrique) + '</td><td class="num">' + Math.ceil(x.taille / 1024) + " Ko</td><td>" + esc(frDate(x.le)) + '<div class="vp-sub2">' + esc(x.par) + "</div></td><td>" +
                    (EDIT && x.etat !== "retiree" ? '<button class="vp-mini is-ko" data-dret="1" type="button">retirer</button>' : x.etat === "retiree" ? "retiree" : "") + "</td></tr>";
            }).join("") + "</tbody></table></div>";
    }

    function valeurChamp(el, c) {
        if (c.type === "f") return Array.prototype.map.call(el.querySelectorAll("input:checked"), function (x) { return x.value; });
        return el.value;
    }

    function attente(map) {
        try { if (map) localStorage.setItem(PENDING, JSON.stringify(map)); return JSON.parse(localStorage.getItem(PENDING) || "{}"); } catch (e) { return {}; }
    }

    function sauver(chemin, valeur) {
        var box = document.querySelector('.vp-field[data-chemin="' + chemin + '"]');
        $("vp-save").textContent = "Enregistrement...";
        return api("/api/videoprotection/campagne/champ", { chemin: chemin, valeur: valeur }).then(function (r) {
            var p = attente(); delete p[chemin]; attente(p);
            var c = rubrique(S.rub).champs.filter(function (x) { return x.chemin === chemin; })[0];
            if (c) { c.valeur = r.valeur; c.etat = r.etat; }
            S.camp.avancement[S.rub] = { total: rubrique(S.rub).champs.length, faits: rubrique(S.rub).champs.filter(function (x) { return x.etat === "confirme" || x.etat === "calcule"; }).length };
            if (box && c) box.outerHTML = champHtml(c);
            renderCampNav();
            $("vp-save").textContent = "Enregistre a " + new Date().toLocaleTimeString("fr-FR");
        }).catch(function (e) {
            if (/Session|Erreur 5|Failed/.test(e.message)) { var p = attente(); p[chemin] = valeur; attente(p); }
            $("vp-save").textContent = "Non enregistre : " + e.message;
            fail(e);
        });
    }

    function rejouerAttente() {
        var p = attente(), cles = Object.keys(p);
        if (!cles.length || !EDIT) return;
        showToast("info", cles.length + " saisie(s) non enregistree(s) renvoyee(s)");
        cles.forEach(function (k) { sauver(k, p[k]); });
    }

    // Fenetre de saisie courte (personne, epreuve)
    function modal(titre, champs, envoyer) {
        $("vp-modal-titre").textContent = titre;
        $("vp-modal-err").textContent = "";
        $("vp-modal-body").innerHTML = champs.map(function (c) {
            var id = "vp-m-" + c.k, v = c.v == null ? "" : c.v;
            var input = c.t === "b" ? '<input type="checkbox" id="' + id + '"' + (v ? " checked" : "") + ">"
                : c.t === "l" ? '<textarea id="' + id + '" rows="2">' + esc(v) + "</textarea>"
                    : '<input type="' + (c.t === "d" ? "date" : "text") + '" id="' + id + '" value="' + esc(v) + '"' + (c.req ? " required" : "") + ">";
            return '<div class="vp-field' + (c.t === "b" ? " is-check" : "") + '"><label for="' + id + '">' + esc(c.lib) + (c.req ? " *" : "") + "</label>" + input + "</div>";
        }).join("");
        $("vp-modal").hidden = false;
        S.modal = function () {
            var out = {};
            champs.forEach(function (c) { var el = $("vp-m-" + c.k); out[c.k] = c.t === "b" ? el.checked : el.value; });
            return envoyer(out).then(function () { $("vp-modal").hidden = true; return loadCamp(); })
                .catch(function (e) { $("vp-modal-err").textContent = e.message; });
        };
    }

    function modalPersonne(p) {
        p = p || {};
        modal(p.id ? "Modifier une habilitation" : "Nouvelle habilitation (une ligne par personne)", [
            { k: "nom", lib: "Nom", v: p.nom, req: 1 }, { k: "prenom", lib: "Prenom", v: p.prenom, req: 1 },
            { k: "fonction", lib: "Fonction", v: p.fonction, req: 1 }, { k: "employeur", lib: "Employeur", v: p.employeur, req: 1 },
            { k: "direct", lib: "Visionnage en direct", v: p.id ? p.direct : true, t: "b" }, { k: "enregistrements", lib: "Relecture des enregistrements", v: p.enregistrements, t: "b" },
            { k: "export", lib: "Export", v: p.export, t: "b" }, { k: "date_habilitation", lib: "Date d'habilitation", v: p.date_habilitation, t: "d" },
            { k: "date_formation", lib: "Date de formation", v: p.date_formation, t: "d" },
            { k: "carte_professionnelle", lib: "Carte professionnelle (prestataire)", v: p.carte_professionnelle },
            { k: "carte_echeance", lib: "Echeance de la carte", v: p.carte_echeance, t: "d" }, { k: "note", lib: "Note", v: p.note, t: "l" }
        ], function (o) { if (p.id) o.id = p.id; return api("/api/videoprotection/personnes", o); });
    }

    function modalEpreuve(e) {
        e = e || {};
        modal(e.id ? "Modifier une epreuve" : "Nouvelle epreuve", [
            { k: "nom", lib: "Epreuve", v: e.nom, req: 1 }, { k: "debut", lib: "Debut", v: e.debut, t: "d" }, { k: "fin", lib: "Fin", v: e.fin, t: "d" },
            { k: "debut_demasquage", lib: "Debut du demasquage", v: e.debut_demasquage, t: "d" }, { k: "fin_demasquage", lib: "Fin du demasquage", v: e.fin_demasquage, t: "d" },
            { k: "note", lib: "Note", v: e.note, t: "l" }
        ], function (o) { if (e.id) o.id = e.id; return api("/api/videoprotection/epreuves", o); });
    }

    // ------------------------------------------------------------ controles et Cerfa
    function lienHtml(l) {
        return l ? ' <button class="vp-mini" type="button" data-lien="' + esc(JSON.stringify(l)) + '">corriger</button>' : "";
    }

    function loadCtl() {
        $("vp-ctl-bloq").innerHTML = '<li class="vp-muted">Calcul en cours...</li>';
        return api("/api/videoprotection/controles").then(function (c) {
            S.ctl = c;
            $("vp-ctl-nb").textContent = c.bloquants.length;
            $("vp-ctl-nav").textContent = c.avertissements.length;
            var li = function (x) { return "<li>" + esc(x.texte) + lienHtml(x.lien) + "</li>"; };
            $("vp-ctl-bloq").innerHTML = c.bloquants.map(li).join("") || '<li class="vp-ok">Aucun</li>';
            $("vp-ctl-av").innerHTML = c.avertissements.map(li).join("") || '<li class="vp-ok">Aucun</li>';
            var dep = c.depot;
            $("vp-card-cerfa").innerHTML = "<b>Cerfa 13806*04</b>" +
                '<div class="vp-cerfa-btns"><a class="vp-btn" href="/api/videoprotection/cerfa?version=projet"><span class="material-symbols-outlined">draft</span>Cerfa PROJET</a>' +
                (dep.possible ? '<a class="vp-btn vp-btn-primary" href="/api/videoprotection/cerfa?version=depot"><span class="material-symbols-outlined">verified</span>Cerfa a deposer</a>'
                    : '<button class="vp-btn" type="button" disabled title="Bloque"><span class="material-symbols-outlined">lock</span>Cerfa a deposer</button>') + "</div>" +
                '<div class="vp-sub2">Le projet porte la mention PROJET sur chaque page et reste toujours possible. Signature et cachet : toujours a la main.</div>' +
                (dep.possible ? "" : '<ul class="vp-list">' + dep.manques.map(function (m) { return "<li>" + esc(m.texte) + lienHtml(m.lien) + "</li>"; }).join("") +
                    (dep.erreurs_cerfa ? "<li>" + dep.erreurs_cerfa + " point(s) bloquant(s) du Cerfa (liste ci-dessous)</li>" : "") + "</ul>");
            var n = c.nombres, p = n.provisoires, m = n.manques;
            $("vp-card-nombres").innerHTML = "<b>Nombres de cameras (rubrique 4-1)</b><div>Unite : " + (n.unite === "appareil" ? "1 appareil = 1 camera" : "1 vue = 1 camera") + "</div>" +
                "<div>Valide a ce jour : " + p.interieures + " interieures, " + p.exterieures + " exterieures, " + p.voie_publique + " voie publique (total " + p.total + ")</div>" +
                (n.complet ? '<div class="vp-ok">Complet : repris tel quel dans le Cerfa</div>' : '<div class="vp-sub2 is-warn">Incomplet : manquent perimetre (' + m.perimetre +
                    " vues), en service (" + m.en_service + " vues), categorie (" + m.categorie + ")</div>");
        }).catch(fail);
    }

    function allerA(l) {
        if (!l) return;
        var t = document.querySelector('.vp-tab[data-tab="' + l.onglet + '"]');
        if (l.onglet === "tri" && (l.filtre || l.q)) {
            document.querySelectorAll("#vp-filters select, #vp-filters input").forEach(function (e) { e.value = ""; });
            Object.keys(l.filtre || {}).forEach(function (k) { var el = $("vp-f-" + k); if (el) el.value = l.filtre[k]; });
            if (l.q) $("vp-q").value = l.q;
            renderTri();
        }
        if (l.onglet === "campagne" && l.rubrique) S.rub = l.rubrique;
        if (t) t.click();
        if (l.onglet === "campagne" && S.camp) {
            renderCampNav(); renderRub();
            if (l.chemin) setTimeout(function () {
                var f = document.querySelector('.vp-field[data-chemin="' + l.chemin + '"]');
                if (f) { f.scrollIntoView({ block: "center" }); f.classList.add("is-flash"); var i = f.querySelector("input,textarea,select"); if (i) i.focus(); }
            }, 50);
        }
    }

    // ------------------------------------------------------------ verrouillage et versions
    var SIGN = ROLES.indexOf("signataire") >= 0;

    function renderLock() {
        var c = S.d.campagne;
        var on = !!(c && c.verrouillee);
        $("vp-lock").hidden = !on;
        if (on) $("vp-lock-txt").textContent = "Campagne " + (c.nom || "") + " : " + (c.statut_lib || "verrouillee") +
            ". Lecture seule : deverrouiller avec un motif (signataire) ou preparer la campagne suivante (onglet Reference et versions).";
    }

    function demanderMotif(msg) {
        return showPromptToast(msg, { okLabel: "Confirmer", cancelLabel: "Annuler" }).then(function (m) {
            if (m == null) return null;
            m = String(m).trim();
            if (m.length < 8) { showToast("error", "Motif trop court (8 caracteres au moins)"); return null; }
            return m;
        });
    }

    function loadVersions() {
        return api("/api/videoprotection/versions").then(function (r) {
            S.ver = r;
            var c = r.campagne, act = [];
            act.push('<span class="vp-count">Campagne : <b>' + esc(c.nom || "-") + "</b> &middot; " + esc(c.statut_lib || "") +
                (c.verrou ? " (version " + c.verrou.numero + (c.verrou.incomplet ? ", deposee incomplete : " + esc(c.verrou.motif) : "") + ")" : "") + "</span>");
            if (EDIT && !c.verrouillee) act.push('<button class="vp-btn" type="button" data-ver="figer"><span class="material-symbols-outlined">photo_camera</span>Figer une version</button>');
            if (SIGN && !c.verrouillee) act.push('<button class="vp-btn vp-btn-primary" type="button" data-ver="verrouiller"><span class="material-symbols-outlined">lock</span>Verrouiller (depot)</button>');
            if (SIGN && c.statut === "verrouillee") {
                act.push('<button class="vp-btn" type="button" data-ver="deverrouiller"><span class="material-symbols-outlined">lock_open</span>Deverrouiller</button>');
                act.push('<button class="vp-btn vp-btn-primary" type="button" data-ver="suivante"><span class="material-symbols-outlined">forward</span>Preparer la campagne suivante</button>');
            }
            $("vp-ver-actions").innerHTML = act.join(" ");
            var NAT = { figee: "Figee", deposee: "Deposee" };
            $("vp-table-ver").tBodies[0].innerHTML = r.versions.map(function (v) {
                var rs = v.resume || {}, p = rs.provisoires || {}, e = v.ecarts;
                var ec = !e ? '<span class="vp-muted">premiere version</span>'
                    : [e.champs_campagne.length ? e.champs_campagne.length + " champ(s) de campagne" : "",
                        e.vues.ajoutees ? e.vues.ajoutees + " vue(s) ajoutee(s)" : "",
                        e.vues.retirees ? e.vues.retirees + " vue(s) retiree(s)" : "",
                        e.vues.modifiees ? e.vues.modifiees + " vue(s) modifiee(s)" : "",
                        e.decisions.nouvelles + e.decisions.changees ? (e.decisions.nouvelles + e.decisions.changees) + " decision(s)" : ""]
                        .filter(Boolean).join(", ") || "aucun ecart";
                return "<tr><td>" + v.numero + (v.courante ? "" : '<div class="vp-sub2">' + esc(v.campagne) + "</div>") + "</td><td>" + esc(v.libelle) +
                    "</td><td>" + (NAT[v.nature] || esc(v.nature)) + "</td><td>" + esc(quand(v.cree_le)) + '<div class="vp-sub2">' + esc(v.cree_par) + "</div></td><td>" +
                    rs.vues + " vues ; valide : " + (p.total != null ? p.total : "?") + " ; " + rs.personnes + " personne(s)</td><td>" + ec + "</td><td>" +
                    (v.integre ? '<span class="vp-badge is-val" title="' + esc(v.sha256) + '">intacte</span>' : '<span class="vp-badge is-rej">ALTEREE</span>') + "</td></tr>";
            }).join("") || '<tr><td colspan="7" class="vp-empty">Aucune version</td></tr>';
        }).catch(fail);
    }

    function actionVersion(a) {
        var p;
        if (a === "figer") {
            p = showPromptToast("Libelle de la version", { okLabel: "Figer", cancelLabel: "Annuler" }).then(function (lib) {
                if (!lib) return;
                return api("/api/videoprotection/versions", { libelle: lib }).then(function (r) { showToast("success", "Version " + r.numero + " figee"); });
            });
        } else if (a === "verrouiller") {
            p = api("/api/videoprotection/controles").then(function (ctl) {
                var inc = !ctl.depot.possible;
                var msg = inc ? "Dossier INCOMPLET (" + ctl.depot.manques.length + " manque(s), " + ctl.depot.erreurs_cerfa + " erreur(s) Cerfa). Motif du verrouillage :"
                    : "Verrouiller la campagne ? Une version deposee est figee et plus rien n'est modifiable sans deverrouillage motive.";
                var q = inc ? demanderMotif(msg) : showConfirmToast(msg, { okLabel: "Verrouiller", cancelLabel: "Annuler" }).then(function (ok) { return ok ? "" : null; });
                return q.then(function (motif) {
                    if (motif == null) return;
                    return api("/api/videoprotection/campagne/verrouiller", { motif: motif, libelle: "Dossier depose" }).then(function (r) {
                        showToast("success", "Campagne verrouillee (version " + r.version + ")");
                    });
                });
            });
        } else if (a === "deverrouiller") {
            p = demanderMotif("Motif du deverrouillage").then(function (m) {
                if (m == null) return;
                return api("/api/videoprotection/campagne/deverrouiller", { motif: m }).then(function () { showToast("success", "Campagne deverrouillee"); });
            });
        } else if (a === "suivante") {
            p = showPromptToast("Nom de la nouvelle campagne", { okLabel: "Preparer", cancelLabel: "Annuler" }).then(function (nom) {
                if (!nom) return;
                return api("/api/videoprotection/campagne/suivante", { nom: nom }).then(function (r) {
                    showToast("success", "Campagne preparee : " + r.personnes + " personne(s) et " + r.epreuves + " epreuve(s) reprises, a confirmer");
                    S.camp = null;
                });
            });
        }
        return p.then(function () { return Promise.all([loadVersions(), load()]); }).catch(fail);
    }

    // ------------------------------------------------------------ plans, textes, faits
    function loadPlans() {
        return Promise.all([api("/api/videoprotection/secteurs"), api("/api/videoprotection/textes"), api("/api/videoprotection/faits")]).then(function (r) {
            var s = r[0], t = r[1].textes, f = r[2];
            var valides = s.secteurs.filter(function (x) { return x.etat === "valide"; }).length;
            $("vp-sect-actions").innerHTML = EDIT && !valides ? '<button class="vp-btn" type="button" data-sect="proposer"><span class="material-symbols-outlined">auto_awesome</span>' +
                (s.secteurs.length ? "Refaire la proposition" : "Proposer des secteurs") + "</button>" : "";
            $("vp-table-sect").tBodies[0].innerHTML = s.secteurs.map(function (x) {
                // "021 021 - DSE" (appareil + nom) : le numero n'est affiche qu'une fois
                var cams = x.cameras.map(function (c) { return String(c).replace(/^(\S+) (?=\1(\s|$))/, ""); });
                return '<tr data-sid="' + esc(x.id) + '"><td>' + (EDIT ? '<input class="vp-sect-nom" type="text" maxlength="80" value="' + esc(x.nom) + '">' : '<div class="vp-sect-titre">' + esc(x.nom) + "</div>") +
                    '<details class="vp-sect-cams"><summary>Voir les ' + cams.length + " camera(s)</summary>" +
                    '<div class="vp-chips">' + cams.map(function (c) { return '<span class="vp-chip">' + esc(c) + "</span>"; }).join("") + "</div></details>" +
                    '</td><td class="num">' + x.cameras.length +
                    "</td><td>" + (x.etat === "valide" ? '<span class="vp-badge is-val">valide</span>' : '<span class="vp-badge is-prop">propose</span>') + '</td><td class="vp-sect-act">' +
                    (EDIT ? '<button class="vp-mini" type="button" data-sect="nom">renommer</button>' + (x.etat !== "valide" ? ' <button class="vp-mini is-ok" type="button" data-sect="valider">valider</button>' : "") : "") +
                    "</td></tr>";
            }).join("") || '<tr><td colspan="4" class="vp-empty">Aucun secteur : lancez la proposition</td></tr>';
            var fonds = Object.keys(s.fonds).map(function (z) { return "zoom " + z + " : " + s.fonds[z] + " tuile(s)"; }).join(", ");
            $("vp-sect-info").innerHTML = s.total + " cameras (appareils) du perimetre circuit en service. Angles dessines : " + s.angles.dessines + " vue(s) sur " + s.angles.total +
                ". Fond en cache : " + esc(fonds || "aucun (plans sur fond blanc)") + "." +
                (s.sans_position.length ? "<br>Sans position sur le plan (" + s.sans_position.length + ") : " + esc(s.sans_position.join(", ")) : "") +
                (s.rattachees.length ? "<br>" + s.rattachees.length + " camera(s) hors des secteurs enregistres, rattachee(s) au plus proche : " + esc(s.rattachees.join(", ")) : "");
            $("vp-plans-btns").innerHTML = Object.keys(s.types).map(function (k) {
                var off = k !== "masse" && !s.secteurs.length;
                return off ? '<button class="vp-btn" type="button" disabled title="Secteurs a proposer">' + esc(s.types[k]) + "</button>"
                    : '<a class="vp-btn" href="/api/videoprotection/plans/' + k + '"><span class="material-symbols-outlined">map</span>' + esc(s.types[k]) + "</a>";
            }).join("");
            $("vp-textes").innerHTML = Object.keys(t).map(function (k) {
                var x = t[k];
                return '<div class="vp-card vp-texte" data-texte="' + k + '"><b>' + esc(x.titre) + "</b> " +
                    (x.relu ? '<span class="vp-badge is-val">relu par ' + esc(x.relu_par) + " le " + esc(quand(x.relu_le)) + "</span>"
                        : '<span class="vp-badge is-prop">projet a relire</span>' + (x.ancienne_relecture ? ' <span class="vp-sub2 is-warn">le modele a change depuis la derniere relecture</span>' : "")) +
                    '<div class="vp-sub2">' + esc(x.fondements) + "</div>" +
                    (x.manques.length ? '<div class="vp-sub2 is-warn">A completer : ' + esc(x.manques.join(", ")) + "</div>" : "") +
                    '<dl class="vp-texte-blocs">' + x.blocs.map(function (b) {
                        return "<dt>" + esc(b.titre) + "</dt><dd>" + esc(b.texte).replace(/\[(a|\u00e0) compl[^\]]+\]/g, function (m) { return '<span class="is-warn">' + m + "</span>"; }) + "</dd>";
                    }).join("") + "</dl>" +
                    '<div class="vp-cerfa-btns"><a class="vp-btn" href="/api/videoprotection/textes/' + k + '.pdf"><span class="material-symbols-outlined">picture_as_pdf</span>PDF</a>' +
                    (EDIT && !x.relu ? '<button class="vp-btn" type="button" data-relu="' + k + '"><span class="material-symbols-outlined">task_alt</span>Marquer comme relu</button>' : "") + "</div></div>";
            }).join("");
            $("vp-faits-form").hidden = !EDIT;
            var ETAT = { a_valider: '<span class="vp-badge is-prop">a valider</span>', valide: '<span class="vp-badge is-val">valide</span>', retire: '<span class="vp-badge is-rej">retire</span>' };
            $("vp-table-faits").tBodies[0].innerHTML = f.imports.map(function (i) {
                return '<tr data-fid="' + esc(i.id) + '"><td>' + esc(i.fichier) + "</td><td>" + esc(quand(i.le)) + '<div class="vp-sub2">' + esc(i.par) + "</div></td><td>" +
                    esc(i.periode.join(" a ")) + '</td><td class="num">' + i.lignes + (i.refus.length ? '<div class="vp-sub2 is-warn">' + i.refus.length + " refusee(s)</div>" : "") +
                    '</td><td class="num">' + i.total + '</td><td class="vp-sub2">Secteurs : ' + esc(i.secteurs.join(", ")) + "<br>Types : " + esc(i.types.join(", ")) +
                    (i.refus.length ? "<br>Refus : " + esc(i.refus.slice(0, 5).map(function (x) { return "ligne " + x.ligne + " (" + x.motif + ")"; }).join(", ")) : "") + "</td><td>" + (ETAT[i.etat] || esc(i.etat)) +
                    (EDIT && i.etat === "a_valider" ? ' <button class="vp-mini is-ok" type="button" data-fait="valider">libelles relus, valider</button>' : "") +
                    (EDIT && i.etat !== "retire" ? ' <button class="vp-mini is-ko" type="button" data-fait="retirer">retirer</button>' : "") + "</td></tr>";
            }).join("") || '<tr><td colspan="7" class="vp-empty">Aucun import (facultatif)</td></tr>';
            $("vp-faits-synth").innerHTML = f.synthese.length ? '<p class="vp-hint"><b>Imports valides, par annee :</b></p><ul class="vp-list">' + f.synthese.map(function (a) {
                return "<li>" + a.annee + " : " + a.total + " fait(s) (" + a.types.map(function (x) { return esc(x.type) + " " + x.nombre; }).join(", ") + ")</li>";
            }).join("") + "</ul>" : "";
        }).catch(fail);
    }

    // ------------------------------------------------------------ dossier complet et liste a traiter
    var STATUT_PIECE = { present: "is-val", incomplet: "is-prop", manquant: "is-rej", sans_objet: "is-weak" };

    function loadDossier() {
        return Promise.all([api("/api/videoprotection/productions"), api("/api/videoprotection/a-traiter")]).then(function (r) {
            var p = r[0], t = r[1];
            $("vp-dos-actions").innerHTML = EDIT ? '<button class="vp-btn" type="button" data-dos="generer"><span class="material-symbols-outlined">picture_as_pdf</span>' +
                (p.verrouillee ? "Dossier de la version deposee" : "Generer le dossier complet (PROJET)") + "</button>" : "";
            $("vp-table-dos").tBodies[0].innerHTML = p.productions.map(function (x) {
                return "<tr><td>" + esc(x.type_lib) + '<div class="vp-sub2">' + esc(x.nom) + "</div></td><td>" + esc(quand(x.le)) + '<div class="vp-sub2">' + esc(x.par) + "</div></td><td>" +
                    (x.projet ? '<span class="vp-badge is-prop">PROJET</span>' : '<span class="vp-badge is-val">version ' + esc(x.version) + "</span>") + '</td><td class="num">' + (x.pages || "") +
                    '</td><td class="vp-sub2 vp-mono">' + esc(x.sha256.slice(0, 16)) + '...</td><td><a class="vp-mini" href="/api/videoprotection/productions/' + encodeURIComponent(x.id) + '.pdf">PDF</a></td></tr>';
            }).join("") || '<tr><td colspan="6" class="vp-empty">Aucun document conserve</td></tr>';
            $("vp-table-bord").tBodies[0].innerHTML = t.bordereau.map(function (x) {
                return "<tr><td>" + esc(x.ref) + "</td><td>" + esc(x.piece) + '</td><td><span class="vp-badge ' + (STATUT_PIECE[x.statut] || "") + '">' + esc(x.statut_lib) + "</span></td><td>" + esc(x.note) + "</td></tr>";
            }).join("");
            function liste(titre, items, rendu) {
                if (!items.length) return "";
                return '<details class="vp-card"><summary><b>' + esc(titre) + "</b> (" + items.length + ")</summary><ul class=\"vp-list\">" + items.map(rendu).join("") + "</ul></details>";
            }
            var CAT = { voie_publique: "voie publique", exterieure: "exterieure", interieure: "interieure", a_classer: "a classer, voie publique : inconnu" };
            $("vp-a-traiter").innerHTML =
                '<p class="vp-hint">Vues de la campagne (perimetre circuit) : ' + t.vues_campagne + " ; vues sur les plans (en service) : " + t.vues_plans +
                (t.zones_completes ? "." : ". <b>Plan des zones incomplet : il reste en PROJET.</b>") + "</p>" +
                liste("Vues sans angle (non classees, voie publique inconnue, en premier)", t.sans_angle, function (x) {
                    return "<li>" + esc(x.camera) + " : " + esc(x.vue) + ' <span class="vp-sub2">(' + esc(CAT[x.categorie] || x.categorie) + ")</span> " +
                        '<a class="vp-mini" target="_blank" rel="noopener" href="' + esc(x.lien.url) + '">dessiner l\'angle</a></li>';
                }) +
                liste("Cameras sans position", t.sans_position, function (x) {
                    return "<li>" + esc(x.camera) + ' <span class="vp-sub2">(' + esc(x.motif) + ")</span> " +
                        '<a class="vp-mini" target="_blank" rel="noopener" href="' + esc(x.lien.url) + '">placer la camera</a></li>';
                }) +
                liste("Ecart entre la campagne et les plans", t.ecart, function (x) {
                    return "<li>" + esc(x.vue) + ' <span class="vp-sub2">(' + esc(x.motif) + ')</span> <button class="vp-mini" type="button" data-tri="' + esc(x.lien.q) + '">voir au tri</button></li>';
                });
        }).catch(fail);
    }

    function suivreJob(jid) {
        var zone = $("vp-dos-avance");
        function tour() {
            api("/api/videoprotection/dossier/jobs/" + encodeURIComponent(jid)).then(function (j) {
                var pct = j.n ? Math.round(100 * j.i / j.n) : 0;
                zone.innerHTML = '<progress max="100" value="' + pct + '"></progress> ' + pct + " % - " + esc(j.etape || "");
                if (j.etat === "termine") {
                    zone.textContent = "Dossier produit : " + (j.pages || "?") + " pages" + (j.projet ? " (PROJET)" : "") + ".";
                    showToast("success", "Dossier produit");
                    loadDossier();
                } else if (j.etat === "erreur") {
                    zone.innerHTML = '<span class="is-warn">' + esc(j.erreur || "Erreur") + "</span>";
                    showToast("error", j.erreur || "Generation impossible");
                } else {
                    setTimeout(tour, 2000);
                }
            }).catch(fail);
        }
        tour();
    }

    function bindPlans() {
        $("vp-pane-plans").addEventListener("click", function (e) {
            var b = e.target.closest("button");
            if (!b) return;
            var p = null;
            if (b.dataset.dos === "generer") {
                b.disabled = true;
                api("/api/videoprotection/dossier", {}).then(function (r) { suivreJob(r.job); }).catch(fail).then(function () { b.disabled = false; });
                return;
            }
            if (b.dataset.tri != null) {
                allerA({ onglet: "tri", q: b.dataset.tri });
                return;
            }
            if (b.dataset.sect === "proposer") {
                p = api("/api/videoprotection/secteurs/proposer", {}).then(function (r) { showToast("success", r.nombre + " secteurs proposes"); });
            } else if (b.dataset.sect) {
                var tr = b.closest("tr"), body = b.dataset.sect === "valider" ? { action: "valider", nom: tr.querySelector("input").value } : { nom: tr.querySelector("input").value };
                p = api("/api/videoprotection/secteurs/" + encodeURIComponent(tr.dataset.sid), body).then(function () { showToast("success", "Secteur enregistre"); });
            } else if (b.dataset.relu) {
                p = showConfirmToast("Confirmer la relecture de ce texte (cette version du modele seulement) ?", { okLabel: "Relu", cancelLabel: "Annuler" }).then(function (ok) {
                    if (ok) return api("/api/videoprotection/textes/" + b.dataset.relu + "/relu", {}).then(function () { showToast("success", "Relecture enregistree"); });
                });
            } else if (b.dataset.fait) {
                p = api("/api/videoprotection/faits/" + encodeURIComponent(b.closest("tr").dataset.fid) + "/" + b.dataset.fait, {}).then(function () { showToast("success", "Import mis a jour"); });
            }
            if (p) p.then(loadPlans).catch(fail);
        });
        $("vp-faits-form").addEventListener("submit", function (e) {
            e.preventDefault();
            var f = $("vp-faits-file").files[0];
            if (!f) return;
            var fd = new FormData();
            fd.append("fichier", f);
            fetch("/api/videoprotection/faits", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() }, body: fd }).then(function (r) {
                return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ("Erreur " + r.status)); return j; });
            }).then(function (j) {
                showToast("success", j.lignes + " ligne(s) importee(s)" + (j.refus ? ", " + j.refus + " refusee(s)" : "") + " : libelles a relire puis valider");
                $("vp-faits-form").reset();
                return loadPlans();
            }).catch(fail);
        });
        $("vp-ver-actions").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-ver]");
            if (b) actionVersion(b.dataset.ver);
        });
    }

    // ------------------------------------------------------------ atelier de l'affichette
    function loadAffiche() {
        return api("/api/videoprotection/affiche").then(function (a) {
            S.aff = a;
            renderAffiche();
            apercuAffiche();
        }).catch(fail);
    }

    function renderAffiche() {
        var a = S.aff, ro = !EDIT || a.verrouillee, dis = ro ? " disabled" : "";
        var champ = function (id, lib, v, modele, long) {
            return '<label class="vp-aff-lib" for="' + id + '">' + esc(lib) + "</label>" +
                (long ? '<textarea id="' + id + '" rows="3"' + dis + ' data-modele="' + esc(modele) + '">' + esc(v) + "</textarea>"
                    : '<input type="text" id="' + id + '" value="' + esc(v) + '"' + dis + ' data-modele="' + esc(modele) + '">');
        };
        $("vp-aff-form").innerHTML =
            '<fieldset class="vp-aff-bloc"><legend>Panneau de gauche</legend>' +
            champ("vp-aff-l1", "Ligne 1", a.entete.l1, a.entete_modele.l1) + champ("vp-aff-l2", "Ligne 2", a.entete.l2, a.entete_modele.l2) +
            champ("vp-aff-lieu", "Lieu", a.entete.lieu, a.entete_modele.lieu) + "</fieldset>" +
            a.blocs.map(function (b, i) {
                var modifie = !!(b.titre || b.texte);
                return '<fieldset class="vp-aff-bloc' + (modifie ? " is-perso" : "") + '" data-cle="' + esc(b.cle) + '"><legend>' + (i + 1) + ". " + esc(b.titre_modele) +
                    (modifie ? ' <span class="vp-badge is-prop">modifie</span>' : "") + "</legend>" +
                    champ("vp-aff-t" + i, "Titre", b.titre || b.titre_modele, b.titre_modele) +
                    champ("vp-aff-x" + i, "Texte", b.texte || b.texte_modele, b.texte_modele, true) +
                    (ro ? "" : '<button class="vp-mini" type="button" data-aff-modele="' + i + '">Revenir au modele</button>') + "</fieldset>";
            }).join("") +
            '<div class="vp-aff-actions">' +
            (ro ? "" : '<button class="vp-btn vp-btn-primary" type="submit"><span class="material-symbols-outlined">save</span>Enregistrer</button>' +
                '<button class="vp-btn" type="button" id="vp-aff-relu"><span class="material-symbols-outlined">task_alt</span>Marquer relue</button>') +
            '<a class="vp-btn vp-btn-ghost" href="/api/videoprotection/textes/affiche.pdf"><span class="material-symbols-outlined">download</span>PDF</a></div>';
        $("vp-aff-etat").innerHTML = (a.verrouillee ? '<span class="vp-badge is-rej">Campagne deposee : lecture seule</span> ' : "") +
            (a.relu ? '<span class="vp-badge is-val">Relue</span> par ' + esc(a.relu_par) + " le " + esc(a.relu_le)
                : '<span class="vp-badge is-prop">A relire</span> l\'affichette porte la mention PROJET') +
            (a.manques && a.manques.length ? '<div class="vp-sub2 is-warn">Donnees manquantes : ' + esc(a.manques.join(", ")) + "</div>" : "");
    }

    function saisieAffiche() {
        var a = S.aff, out = { blocs: {}, entete: { l1: $("vp-aff-l1").value, l2: $("vp-aff-l2").value, lieu: $("vp-aff-lieu").value } };
        a.blocs.forEach(function (b, i) { out.blocs[b.cle] = { titre: $("vp-aff-t" + i).value, texte: $("vp-aff-x" + i).value }; });
        return out;
    }

    function apercuAffiche() {
        var n = (S.affN = (S.affN || 0) + 1);
        $("vp-aff-img").classList.add("is-busy");
        return api("/api/videoprotection/affiche/apercu", saisieAffiche()).then(function (r) {
            if (n !== S.affN) return;                   // une saisie plus recente est en cours
            $("vp-aff-img").src = "data:image/png;base64," + r.png;
            $("vp-aff-img").classList.remove("is-busy");
        }).catch(fail);
    }

    function bindAffiche() {
        var f = $("vp-aff-form");
        f.addEventListener("input", function () {
            clearTimeout(S.affT);
            S.affT = setTimeout(apercuAffiche, 600);
        });
        f.addEventListener("click", function (e) {
            var b = e.target.closest("button[data-aff-modele]");
            if (b) {
                var i = b.dataset.affModele;
                $("vp-aff-t" + i).value = $("vp-aff-t" + i).dataset.modele;
                $("vp-aff-x" + i).value = $("vp-aff-x" + i).dataset.modele;
                apercuAffiche();
                return;
            }
            if (e.target.closest("#vp-aff-relu")) {
                showConfirmToast("Marquer l'affichette comme relue, telle qu'elle est enregistree ? Enregistrez d'abord vos modifications.",
                    { okLabel: "Marquer relue", cancelLabel: "Annuler" }).then(function (ok) {
                    if (ok) return api("/api/videoprotection/textes/affiche/relu", {}).then(function () { showToast("success", "Affichette relue"); return loadAffiche(); });
                }).catch(fail);
            }
        });
        f.addEventListener("submit", function (e) {
            e.preventDefault();
            api("/api/videoprotection/affiche", saisieAffiche()).then(function (r) {
                showToast("success", "Affichette enregistree (" + r.modifies + " element(s) modifie(s)) : a relire");
                return loadAffiche();
            }).catch(fail);
        });
    }

    // ------------------------------------------------------------ evenements
    function bind() {
        bindAffiche();
        bindPlans();
        document.querySelectorAll(".vp-tab").forEach(function (b) {
            b.addEventListener("click", function () {
                S.tab = b.dataset.tab;
                document.querySelectorAll(".vp-tab").forEach(function (x) { x.classList.toggle("is-on", x === b); });
                document.querySelectorAll(".vp-pane").forEach(function (p) { p.hidden = p.id !== "vp-pane-" + S.tab; });
                if (S.tab === "rapp" && !S.rapp) loadRapp();
                if (S.tab === "comptes") loadComptes();
                if (S.tab === "classement") loadClassement();
                if (S.tab === "campagne" && !S.camp) loadCamp();
                if (S.tab === "controles") loadCtl();
                if (S.tab === "plans") { loadPlans(); loadDossier(); }
                if (S.tab === "ref") loadVersions();
                if (S.tab === "affiche") loadAffiche();
                if (history.replaceState) history.replaceState(null, "", "#" + S.tab);
            });
        });
        var h = (location.hash || "").slice(1);
        var t = h && document.querySelector('.vp-tab[data-tab="' + h.replace(/[^a-z]/g, "") + '"]');
        if (t) t.click();
        // Decisions proposees (comptes)
        ["vp-dec-type", "vp-dec-etat"].forEach(function (id) { $(id).addEventListener("change", renderDecisions); });
        $("vp-table-dec").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-decision]");
            if (b) decider(b.closest("tr").dataset.id, b.dataset.decision, b.closest("tr").dataset.motif === "1");
        });
        $("vp-ev-statut").addEventListener("change", renderEvolDetail);
        // Classement par secteur
        $("vp-cl-secteur").addEventListener("change", function () { S.clSect = this.value; renderClassement(); });
        $("vp-cl-liste").addEventListener("change", function (e) {
            if (e.target.matches("input[data-uuid]")) compterClassement();
        });
        $("vp-cl-valider").addEventListener("click", validerClassement);
        // Liens "corriger" des controles
        $("vp-pane-controles").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-lien]");
            if (b) allerA(JSON.parse(b.dataset.lien));
        });
        // Campagne : navigation, sauvegarde champ par champ, listes
        $("vp-rub-list").addEventListener("click", function (e) {
            var li = e.target.closest("li[data-rub]");
            if (!li) return;
            S.rub = li.dataset.rub;
            renderCampNav(); renderRub();
        });
        $("vp-rub-form").addEventListener("change", function (e) {
            var f = e.target.closest(".vp-field[data-chemin]");
            if (!f || !EDIT) return;
            var c = rubrique(S.rub).champs.filter(function (x) { return x.chemin === f.dataset.chemin; })[0];
            sauver(c.chemin, valeurChamp(c.type === "f" ? f.querySelector(".vp-fin") : e.target, c));
        });
        $("vp-rub-form").addEventListener("click", function (e) {
            var b = e.target.closest("button[data-confirmer]");
            if (!b) return;
            var ch = b.closest(".vp-field").dataset.chemin;
            api("/api/videoprotection/campagne/champ", { chemin: ch, action: "confirmer" }).then(loadCamp).catch(fail);
        });
        $("vp-rub-ok").addEventListener("click", function () {
            var r = rubrique(S.rub);
            showConfirmToast("Tout est exact dans \"" + r.titre + "\" ? Les champs repris non vides passent a confirme ; les champs vides restent a fournir.",
                { okLabel: "Confirmer", cancelLabel: "Annuler" }).then(function (ok) {
                if (!ok) return;
                return api("/api/videoprotection/campagne/rubrique/" + r.id + "/confirmer", {}).then(function (x) {
                    showToast("success", x.confirmes + " element(s) confirme(s)" + (x.refuses ? ", " + x.refuses + " incomplet(s) laisse(s) a confirmer" : ""));
                    return loadCamp();
                });
            }).catch(fail);
        });
        $("vp-rub-liste").addEventListener("click", function (e) {
            var b = e.target.closest("button");
            if (!b) return;
            var tr = b.closest("tr");
            if (b.id === "vp-pers-add") return modalPersonne();
            if (b.id === "vp-epr-add") return modalEpreuve();
            if (b.dataset.nommer) { var li = b.closest("li"); return modalPersonne({ employeur: li.dataset.employeur, fonction: li.dataset.fonction }); }
            if (b.dataset.pedit) return modalPersonne(S.camp.personnes.filter(function (p) { return p.id === tr.dataset.pid; })[0]);
            if (b.dataset.eedit) return modalEpreuve(S.camp.epreuves.filter(function (x) { return x.id === tr.dataset.eid; })[0]);
            var url = b.dataset.pact ? "/api/videoprotection/personnes/" + encodeURIComponent(tr.dataset.pid) + "/" + b.dataset.pact
                : b.dataset.eact ? "/api/videoprotection/epreuves/" + encodeURIComponent(tr.dataset.eid) + "/" + b.dataset.eact
                    : b.dataset.dret ? "/api/videoprotection/documents/" + encodeURIComponent(tr.dataset.did) + "/retirer" : null;
            if (!url) return;
            var grave = /(retirer|supprimer)$/.test(url), supp = /supprimer$/.test(url);
            (grave ? showConfirmToast(supp ? "Supprimer cette personne de la liste ? Elle disparait du dossier (trace gardee dans le journal du module)."
                : b.dataset.dret ? "Retirer cette piece ? Le fichier est conserve, marque retire." : "Retirer cette ligne ? Elle reste conservee, marquee retiree.",
                { okLabel: supp ? "Supprimer" : "Retirer", cancelLabel: "Annuler" }) : Promise.resolve(true)).then(function (ok) {
                if (ok) return api(url, {}).then(loadCamp);
            }).catch(fail);
        });
        $("vp-rub-liste").addEventListener("submit", function (e) {
            if (e.target.id !== "vp-doc-form") return;
            e.preventDefault();
            var fd = new FormData();
            fd.append("fichier", $("vp-doc-file").files[0]);
            fd.append("rubrique", $("vp-doc-rub").value);
            fetch("/api/videoprotection/documents", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() }, body: fd })
                .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || "Erreur"); return j; }); })
                .then(function () { showToast("success", "Piece deposee"); return loadCamp(); }).catch(fail);
        });
        $("vp-modal-form").addEventListener("submit", function (e) { e.preventDefault(); if (S.modal) S.modal(); });
        $("vp-modal-cancel").addEventListener("click", function () { $("vp-modal").hidden = true; });

        $("vp-table-sans").addEventListener("click", function (e) {
            var pb = e.target.closest("button[data-decision]");
            if (pb) { decider(pb.closest(".vp-prop-sort").dataset.pid, pb.dataset.decision); return; }
            var b = e.target.closest("button[data-sort]");
            if (!b) return;
            var tr = b.closest("tr");
            api("/api/videoprotection/rapprochement/" + encodeURIComponent(tr.dataset.id) + "/sort",
                { sort: tr.querySelector("select").value, note: tr.querySelector("input").value })
                .then(function () { showToast("success", "Decision enregistree"); return loadComptes(); }).catch(fail);
        });
        ["vp-q", "vp-f-site", "vp-f-type", "vp-f-presence", "vp-f-angle", "vp-f-origine", "vp-f-alerte"].concat(CHAMPS.map(function (c) { return "vp-f-" + c; })).forEach(function (id) {
            $(id).addEventListener(id === "vp-q" ? "input" : "change", renderTri);
        });
        $("vp-f-reset").addEventListener("click", function () {
            document.querySelectorAll("#vp-filters select, #vp-filters input").forEach(function (e) { e.value = ""; });
            renderTri();
        });
        // Selection : clic sur la ligne (ou sa case) = bascule ; Maj + clic = toute la plage
        // depuis la derniere ligne cliquee (lignes affichees, dans l'ordre affiche).
        $("vp-table-tri").addEventListener("mousedown", function (e) {
            if (e.shiftKey && e.target.closest("tbody tr[data-cle]")) e.preventDefault();  // pas de selection de texte
        });
        $("vp-table-tri").addEventListener("click", function (e) {
            if (!EDIT) return;
            var tr = e.target.closest("tbody tr[data-cle]");
            if (!tr || e.target.closest("a, button, select, label, textarea, .vp-cap-ico")) return;
            var cle = tr.dataset.cle, chk = e.target.type === "checkbox";
            var on = chk ? e.target.checked : !S.sel[cle];
            var cles = [cle];
            if (e.shiftKey && S.ancreTri && S.ancreTri !== cle) {
                var ordre = visibleTri().map(function (v) { return v.cle; });
                var i = ordre.indexOf(S.ancreTri), j = ordre.indexOf(cle);
                if (i >= 0 && j >= 0) cles = ordre.slice(Math.min(i, j), Math.max(i, j) + 1);
            }
            cles.forEach(function (k) { if (on) S.sel[k] = 1; else delete S.sel[k]; });
            S.ancreTri = cle;
            majSelTri();
        });
        // Apercu de la derniere capture deja enregistree (aucun appel a la camera)
        var pop = null;
        $("vp-table-tri").addEventListener("mouseover", function (e) {
            var ico = e.target.closest(".vp-cap-ico");
            if (!ico) return;
            if (!pop) { pop = document.createElement("div"); pop.className = "vp-cap-pop"; document.body.appendChild(pop); }
            pop.innerHTML = '<img alt="" src="/api/videoprotection/vues/' + encodeURIComponent(ico.dataset.cap) + '/capture">' +
                '<div class="vp-sub2">Derniere capture enregistree : ' + esc(ico.dataset.capLe) + "</div>";
            var r = ico.getBoundingClientRect(), l = 360, h = 240;
            var x = Math.min(r.right + 8, window.innerWidth - l - 8);
            var y = r.top + h > window.innerHeight - 8 ? Math.max(8, window.innerHeight - h - 8) : r.top;
            pop.style.left = x + "px"; pop.style.top = y + "px"; pop.hidden = false;
        });
        $("vp-table-tri").addEventListener("mouseout", function (e) {
            if (pop && e.target.closest(".vp-cap-ico")) pop.hidden = true;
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
