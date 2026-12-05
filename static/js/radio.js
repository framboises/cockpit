/*
 * Page Radio par epreuve (/radio, radio_page.py). Lecture seule.
 * Donnee absente du lot = "indisponible", jamais zero. SEC EVENTS (piste: true)
 * = charge normale de procedures piste, jamais une saturation (gris neutre).
 * Textes du modele local (resume, titre, synthese, proposition) = propositions.
 * Toute valeur venue de l'API passe par esc() avant le DOM.
 */
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var MAX_IDS = 50;
  var PROP = '<span class="rp-prop" title="Texte redige automatiquement, a verifier">proposition du modèle local</span>';
  var NA = '<p class="rp-na">indisponible</p>';
  var GREY = "#9ca3af";

  var NATURES = {
    secours: "Secours", securite: "Sécurité", flux_saturation: "Flux / saturation",
    stationnement: "Stationnement", circulation: "Circulation", enfant_perdu: "Enfant perdu",
    objet_perdu: "Objet perdu", technique: "Technique", logistique: "Logistique",
    procedure_piste: "Procédure piste", accreditation_billetterie: "Accréditation / billetterie",
    information: "Information", routine_radio: "Routine radio", autre: "Autre"
  };
  var GRAVITES = ["Routine", "Gravité 1", "Gravité 2", "Gravité 3"];
  var NIVEAUX = { tendu: "Tendu", sature: "Saturé", complet: "Complet" };
  var STATUTS = { a_valider: "À valider", valide: "Validé", rejete: "Rejeté" };
  var ETAPES = {
    signalement: "signalement", demande: "demande", acquittement: "acquittement",
    engagement: "engagement", sur_place: "sur place", resolution: "résolution",
    alerte: "alerte", evacuation_ou_poste_soins: "évacuation ou poste de soins"
  };
  var DEMANDES = {
    information: "Information", intervention: "Intervention", materiel: "Matériel",
    renfort: "Renfort", moyen_secours: "Moyen de secours", autre: "Autre"
  };
  var PROBLEMES = {
    localisation_imprecise: "Localisation imprécise", acces_difficile: "Accès difficile",
    communication_radio: "Communication radio"
  };

  var state = { event: "", year: null, data: null, charts: {}, txReg: [], sfNature: "", sfGravite: "" };

  // ---------------------------------------------------------------- utilitaires
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) {
            var e = new Error(j.error || ("HTTP " + r.status));
            e.status = r.status;
            throw e;
          }
          return j;
        });
      });
  }
  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function nb(v) { return isNum(v) ? v.toLocaleString("fr-FR") : "indisponible"; }
  function fmtDur(s) {
    if (!isNum(s)) return "indisponible";
    s = Math.round(s);
    if (s < 60) return s + " s";
    var m = Math.floor(s / 60), r = s % 60;
    return m + " min" + (r ? " " + r + " s" : "");
  }
  function pct(v) { return isNum(v) ? Math.round(v * 100) + " %" : "indisponible"; }
  // "AAAA-MM-JJ HH:MM[:SS]" (heure de Paris) -> "JJ/MM HH:MM"
  function hm(t) {
    var m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(t || ""));
    return m ? m[3] + "/" + m[2] + " " + m[4] + ":" + m[5] : String(t || "");
  }
  function hmOnly(t) {
    var m = /[ T](\d{2}:\d{2})/.exec(String(t || ""));
    return m ? m[1] : String(t || "");
  }
  // Dates serveur : ISO UTC, parfois sans fuseau (pymongo naif) -> forcer UTC
  function parseUtc(iso) {
    var t = String(iso);
    if (/T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(t)) t += "Z";
    return new Date(t);
  }
  function fmtDateTime(iso) {
    if (!iso) return "indisponible";
    var d = parseUtc(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleString("fr-FR", { timeZone: "Europe/Paris", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  // expire_at = minuit Paris du lendemain du dernier jour conserve
  function fmtEcheance(iso) {
    if (!iso) return "indisponible";
    var d = parseUtc(iso);
    if (isNaN(d.getTime())) return String(iso);
    d = new Date(d.getTime() - 1000);
    return d.toLocaleDateString("fr-FR", { timeZone: "Europe/Paris", day: "2-digit", month: "2-digit", year: "numeric" }) + " inclus";
  }
  function natureLabel(n) { return NATURES[n] || (n ? String(n) : "Non précisée"); }
  function graviteBadge(g) {
    if (!isNum(g) || g < 0 || g > 3) return "";
    return '<span class="rp-badge rp-g' + g + '">' + esc(GRAVITES[g]) + "</span>";
  }
  function niveauBadge(n) {
    if (!n) return "";
    var cls = NIVEAUX[n] ? " rp-niv-" + n : "";
    return '<span class="rp-badge' + cls + '">' + esc(NIVEAUX[n] || n) + "</span>";
  }
  function statutBadge(s) {
    if (!s) return "";
    var cls = STATUTS[s] ? " rp-st-" + s : "";
    return '<span class="rp-badge' + cls + '">' + esc(STATUTS[s] || s) + "</span>";
  }
  function etapeLabel(k) {
    return String(k).split("->").map(function (p) { return ETAPES[p] || p.replace(/_/g, " "); }).join(" → ");
  }
  // Texte du modele local, toujours libelle comme une proposition
  function propText(t) {
    if (!t) return "";
    return '<div class="rp-item-text">' + PROP + esc(t) + "</div>";
  }
  function propList(arr) {
    if (!Array.isArray(arr) || !arr.length) return '<p class="rp-note">Aucun élément.</p>';
    return "<ul>" + arr.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>";
  }
  // Enregistre une liste de tx_ids et rend les attributs d'une ligne cliquable
  function txAttrs(ids, titre) {
    if (!Array.isArray(ids) || !ids.length) return { cls: "", attr: "", ecoute: "" };
    state.txReg.push({ ids: ids, titre: titre || "Extraits" });
    var k = state.txReg.length - 1;
    return {
      cls: " is-click",
      attr: ' data-tx="' + k + '" tabindex="0" role="button"',
      ecoute: '<span class="rp-ecoute"><span class="material-symbols-outlined">headphones</span>' + ids.length + " échange" + (ids.length > 1 ? "s" : "") + "</span>"
    };
  }
  // Ligne generique d'episode (sans fiche, signaux, exemples, temps forts)
  function episodeItem(ep, extraHead, extraBody) {
    var titre = (ep.canal || "") + " - " + hm(ep.debut);
    var t = txAttrs(ep.tx_ids, titre);
    var head = '<span class="rp-time">' + esc(hm(ep.debut)) + "</span>";
    if (ep.canal) head += '<span class="rp-chip">' + esc(ep.canal) + "</span>";
    if (ep.nature) head += "<span>" + esc(natureLabel(ep.nature)) + "</span>";
    if (isNum(ep.gravite)) head += graviteBadge(ep.gravite);
    if (extraHead) head += extraHead;
    if (Array.isArray(ep.lieux) && ep.lieux.length) head += "<span>" + esc(ep.lieux.join(", ")) + "</span>";
    head += t.ecoute;
    return '<div class="rp-item' + t.cls + '"' + t.attr + '><div class="rp-item-head">' + head + "</div>" + propText(ep.resume) + (extraBody || "") + "</div>";
  }

  function destroyChart(k) {
    if (state.charts[k]) { state.charts[k].destroy(); delete state.charts[k]; }
  }

  // ---------------------------------------------------------------- bandeau
  function renderKpis(lot) {
    var el = $("rp-kpis");
    if (!lot) {
      el.innerHTML = '<div class="rp-kpi"><div class="rp-kpi-label">Lot radio</div><div class="rp-kpi-value"><small>indisponible</small></div></div>';
      return;
    }
    var couv = isNum(lot.fiches_rattachees) && isNum(lot.fiches_total)
      ? esc(nb(lot.fiches_rattachees)) + " <small>/ " + esc(nb(lot.fiches_total)) + "</small>"
      : "<small>indisponible</small>";
    var delai = isNum(lot.delai_appel_fiche_median_min) ? esc(fmtDur(lot.delai_appel_fiche_median_min * 60)) : "<small>indisponible</small>";
    var tiles = [
      ["Fiches couvertes par la radio", couv, "fiches rattachées / fiches de l'épreuve"],
      ["Échanges rattachés aux fiches", isNum(lot.echanges_rattaches) ? esc(nb(lot.echanges_rattaches)) : "<small>indisponible</small>",
        isNum(lot.liens) ? esc(nb(lot.liens)) + " liens" : ""],
      ["Délai médian radio → fiche", delai,
        isNum(lot.delai_appel_fiche_p75_min) ? "75 % sous " + esc(fmtDur(lot.delai_appel_fiche_p75_min * 60)) : ""],
      ["Importé le", '<small>' + esc(fmtDateTime(lot.imported_at)) + "</small>", ""],
      ["Conservation jusqu'au", '<small>' + esc(fmtEcheance(lot.expire_at)) + "</small>", "puis purge automatique"]
    ];
    el.innerHTML = tiles.map(function (t) {
      return '<div class="rp-kpi"><div class="rp-kpi-label">' + esc(t[0]) + '</div><div class="rp-kpi-value">' + t[1] + "</div>" +
        (t[2] ? '<div class="rp-kpi-foot">' + t[2] + "</div>" : "") + "</div>";
    }).join("");
  }

  // ---------------------------------------------------------------- frise
  function renderFrise(an) {
    destroyChart("frise");
    var body = $("rp-frise-body");
    var frise = an && an.frise;
    if (!frise || !Array.isArray(frise.serie) || !frise.serie.length) {
      body.innerHTML = NA;
      $("rp-frise-sub").textContent = "";
      return;
    }
    body.innerHTML = '<div class="rp-chart-box"><canvas id="rp-frise"></canvas></div>';
    $("rp-frise-sub").textContent = "Pas de " + (frise.pas_min || 15) + " min, heure de Paris" +
      (frise.waze_disponible ? "" : " - retard Waze indisponible");
    if (typeof Chart === "undefined") { body.innerHTML = '<p class="rp-na">Graphique indisponible (Chart.js non chargé)</p>'; return; }
    var s = frise.serie;
    var col = function (k) { return s.map(function (p) { return isNum(p[k]) ? p[k] : null; }); };
    var datasets = [
      { type: "bar", label: "Messages (opérationnels)", data: col("messages"), backgroundColor: "rgba(37, 99, 235, .55)", yAxisID: "y", stack: "msg", order: 3 },
      { type: "bar", label: "Messages piste (SEC EVENTS)", data: col("messages_piste"), backgroundColor: GREY, yAxisID: "y", stack: "msg", order: 3 },
      { type: "line", label: "Fiches", data: col("fiches"), borderColor: "#16a34a", backgroundColor: "#16a34a", yAxisID: "y", pointRadius: 0, borderWidth: 2, tension: .2, order: 1 },
      { type: "line", label: "Sans fiche", data: col("sans_fiche"), borderColor: "#7c3aed", backgroundColor: "#7c3aed", yAxisID: "y", pointRadius: 0, borderWidth: 2, tension: .2, order: 1 },
      { type: "line", label: "Signaux de saturation", data: col("signaux_saturation"), borderColor: "#ea580c", backgroundColor: "#ea580c", yAxisID: "y2", pointRadius: 2, borderWidth: 1.5, stepped: true, order: 0 },
      { type: "line", label: "Gravité max", data: col("gravite_max"), borderColor: "rgba(220, 38, 38, .45)", backgroundColor: "#dc2626", yAxisID: "y2", pointRadius: 0, borderWidth: 1, borderDash: [4, 3], stepped: true, order: 0 }
    ];
    var scales = {
      x: { stacked: true, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 14, font: { size: 11 } }, grid: { display: false } },
      y: { stacked: true, beginAtZero: true, title: { display: true, text: "messages, fiches" } },
      y2: { position: "right", beginAtZero: true, suggestedMax: 3, grid: { drawOnChartArea: false }, ticks: { precision: 0 }, title: { display: true, text: "gravité, signaux" } }
    };
    if (frise.waze_disponible) {
      datasets.push({ type: "line", label: "Retard Waze (min)", data: s.map(function (p) { return isNum(p.waze_retard_s) ? Math.round(p.waze_retard_s / 6) / 10 : null; }),
        borderColor: "#0891b2", backgroundColor: "#0891b2", yAxisID: "yw", pointRadius: 0, borderWidth: 1.5, spanGaps: false, order: 0, hidden: true });
      scales.yw = { position: "right", beginAtZero: true, grid: { drawOnChartArea: false }, title: { display: true, text: "Waze (min)" } };
    }
    state.charts.frise = new Chart($("rp-frise"), {
      data: { labels: s.map(function (p) { return hm(p.t); }), datasets: datasets },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, font: { size: 11 } } },
          tooltip: { callbacks: { label: function (c) { return c.dataset.label + " : " + (c.raw == null ? "indisponible" : c.raw); } } }
        },
        scales: scales
      }
    });
  }

  // ---------------------------------------------------------------- charge
  function renderCharge(an) {
    var el = $("rp-charge");
    var ch = an && an.charge;
    if (!ch || !ch.canaux || typeof ch.canaux !== "object") { el.innerHTML = NA; $("rp-charge-sub").textContent = ""; return; }
    $("rp-charge-sub").textContent = "Occupation = part du quart d'heure où le canal parle";
    var names = Object.keys(ch.canaux);
    var rows = names.map(function (n) {
      var c = ch.canaux[n] || {};
      var pic = null;
      (Array.isArray(c.serie) ? c.serie : []).forEach(function (p) {
        if (isNum(p.occupation) && (!pic || p.occupation > pic.occupation)) pic = p;
      });
      return { nom: n, piste: c.piste === true, messages: c.messages, parole_h: c.parole_h, pic: pic };
    });
    var max = 0;
    rows.forEach(function (r) { if (isNum(r.messages) && r.messages > max) max = r.messages; });
    function line(r) {
      var w = isNum(r.messages) && max ? Math.max(1, Math.round(r.messages / max * 100)) : 0;
      var meta = esc(nb(r.messages)) + " msg";
      if (isNum(r.parole_h)) meta += " - " + esc(String(Math.round(r.parole_h * 10) / 10).replace(".", ",")) + " h de parole";
      if (r.pic) meta += " - pic " + esc(pct(r.pic.occupation)) + " à " + esc(hm(r.pic.t));
      return '<div class="rp-canal' + (r.piste ? " is-piste" : "") + '"><span class="rp-canal-name" title="' + esc(r.nom) + '">' + esc(r.nom) +
        '</span><span class="rp-canal-bar"><i style="width:' + w + '%"></i></span><span class="rp-canal-meta">' + meta + "</span></div>";
    }
    var byMsg = function (a, b) { return (b.messages || 0) - (a.messages || 0); };
    var ops = rows.filter(function (r) { return !r.piste; }).sort(byMsg);
    var piste = rows.filter(function (r) { return r.piste; }).sort(byMsg);
    var html = '<div class="rp-group-title">Canaux opérationnels</div>' + (ops.length ? ops.map(line).join("") : '<p class="rp-note">Aucun canal.</p>');
    if (Array.isArray(ch.pics_operationnels) && ch.pics_operationnels.length) {
      html += "<h3>Pics de charge opérationnels</h3>" + picsTable(ch.pics_operationnels.slice(0, 8));
    }
    if (piste.length) {
      html += '<div class="rp-group-title is-piste">Piste</div>' +
        '<div class="rp-piste-note">Charge normale de procédures piste : ce n\'est pas une saturation.</div>' + piste.map(line).join("");
      if (Array.isArray(ch.pics_piste) && ch.pics_piste.length) {
        html += "<h3>Pics de charge piste</h3>" + picsTable(ch.pics_piste.slice(0, 5));
      }
    }
    el.innerHTML = html;
  }
  function picsTable(list) {
    return '<div class="rp-table-wrap"><table class="rp-table"><thead><tr><th>Quart d\'heure</th><th>Canal</th><th class="num">Messages</th><th class="num">Parole</th><th class="num">Occupation</th></tr></thead><tbody>' +
      list.map(function (p) {
        return '<tr><td class="nowrap">' + esc(hm(p.t)) + "</td><td>" + esc(p.canal) + '</td><td class="num">' + esc(nb(p.messages)) +
          '</td><td class="num">' + esc(fmtDur(p.parole_s)) + '</td><td class="num">' + esc(pct(p.occupation)) + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  // ---------------------------------------------------------------- sans fiche
  function renderSansFiche(an) {
    var el = $("rp-sansfiche");
    var sf = an && an.sans_fiche;
    if (!sf) { el.innerHTML = NA; return; }
    var liste = Array.isArray(sf.liste) ? sf.liste : [];
    var natures = {};
    liste.forEach(function (e) { if (e.nature) natures[e.nature] = (natures[e.nature] || 0) + 1; });
    var natOpts = Object.keys(natures).sort(function (a, b) { return natures[b] - natures[a]; }).map(function (n) {
      return '<option value="' + esc(n) + '"' + (state.sfNature === n ? " selected" : "") + ">" + esc(natureLabel(n)) + " (" + natures[n] + ")</option>";
    }).join("");
    var gravOpts = [3, 2, 1, 0].map(function (g) {
      return '<option value="' + g + '"' + (state.sfGravite === String(g) ? " selected" : "") + ">" + esc(GRAVITES[g]) + (g ? " et plus" : "") + "</option>";
    }).join("");
    var filtered = liste.filter(function (e) {
      if (state.sfNature && e.nature !== state.sfNature) return false;
      if (state.sfGravite !== "" && !(isNum(e.gravite) && e.gravite >= Number(state.sfGravite))) return false;
      return true;
    });
    var head = '<p class="rp-note">Épisodes d\'incident à la radio : ' + esc(nb(sf.episodes_incident)) + ", dont " + esc(nb(sf.couverts)) +
      " couverts par une fiche. Liste des épisodes sans fiche : " + esc(nb(liste.length)) + ".</p>";
    var filters = '<div class="rp-filters"><label>Nature <select id="rp-sf-nature"><option value="">Toutes</option>' + natOpts +
      '</select></label><label>Gravité <select id="rp-sf-gravite"><option value="">Toutes</option>' + gravOpts +
      "</select></label><span class=\"rp-sub\">" + esc(nb(filtered.length)) + " affiché" + (filtered.length > 1 ? "s" : "") + "</span></div>";
    el.innerHTML = head + filters + (filtered.length ? '<div class="rp-list">' + filtered.map(function (e) { return episodeItem(e); }).join("") + "</div>"
      : '<p class="rp-note">Aucun épisode pour ces filtres.</p>');
    $("rp-sf-nature").addEventListener("change", function () { state.sfNature = this.value; renderSansFiche(an); });
    $("rp-sf-gravite").addEventListener("change", function () { state.sfGravite = this.value; renderSansFiche(an); });
  }

  // ---------------------------------------------------------------- saturations
  function renderSaturations(an) {
    var el = $("rp-saturations");
    var sat = an && an.saturations;
    if (!sat) { el.innerHTML = NA; return; }
    var html = "";
    if (!sat.scans_disponibles) html += '<p class="rp-note">Scans des portes : indisponibles pour cette épreuve.</p>';
    var pl = Array.isArray(sat.par_lieu) ? sat.par_lieu : [];
    html += "<h3>Par lieu</h3>";
    if (pl.length) {
      html += '<div class="rp-table-wrap"><table class="rp-table"><thead><tr><th>Lieu</th><th class="num">Signaux</th><th>Niveau max</th><th>Premier</th><th>Dernier</th>' +
        (sat.scans_disponibles ? "<th>Scans (heure avant / après)</th>" : "") + "</tr></thead><tbody>" +
        pl.map(function (l) {
          var scans = "";
          if (sat.scans_disponibles) {
            scans = "<td>" + (Array.isArray(l.scans) && l.scans.length ? l.scans.map(function (s) {
              return esc(s.porte) + " : " + esc(nb(s.scans_heure_avant)) + " / " + esc(nb(s.scans_heure_apres));
            }).join("<br>") : "indisponible") + "</td>";
          }
          return "<tr><td>" + esc(l.lieu) + '</td><td class="num">' + esc(nb(l.signaux)) + "</td><td>" + niveauBadge(l.niveau_max) +
            '</td><td class="nowrap">' + esc(hm(l.premier)) + '</td><td class="nowrap">' + esc(hm(l.dernier)) + "</td>" + scans + "</tr>";
        }).join("") + "</tbody></table></div>";
    } else {
      html += '<p class="rp-note">Aucun lieu.</p>';
    }
    var sg = Array.isArray(sat.signaux) ? sat.signaux : [];
    html += "<h3>Signaux (" + esc(nb(sg.length)) + ")</h3>";
    html += sg.length ? '<div class="rp-list">' + sg.map(function (s) {
      var extra = niveauBadge(s.niveau) + (s.lieu ? "<span>" + esc(s.lieu) + "</span>" : "");
      var cons = Array.isArray(s.consignes) && s.consignes.length
        ? '<div class="rp-item-text rp-sub">' + PROP + 'Consignes : ' + esc(s.consignes.join(" ; ")) + "</div>" : "";
      return episodeItem({ canal: s.canal, debut: s.debut, resume: s.resume, tx_ids: s.tx_ids }, extra, cons);
    }).join("") + "</div>" : '<p class="rp-note">Aucun signal.</p>';
    el.innerHTML = html;
  }

  // ---------------------------------------------------------------- delais
  function renderDelais(an) {
    var el = $("rp-delais");
    var d = an && an.delais;
    if (!d) { el.innerHTML = NA; return; }
    var html = "";
    var pe = d.par_etape && typeof d.par_etape === "object" ? Object.keys(d.par_etape) : [];
    html += "<h3>Délais par étape</h3>";
    html += pe.length ? delaisTable(d.par_etape, pe.sort(function (a, b) { return (d.par_etape[b].n || 0) - (d.par_etape[a].n || 0); }))
      : '<p class="rp-note">indisponible</p>';
    if (d.note) html += '<p class="rp-note">' + esc(d.note) + "</p>";
    var dt = d.demandes_par_type && typeof d.demandes_par_type === "object" ? Object.keys(d.demandes_par_type) : [];
    if (dt.length) {
      html += "<h3>Demandes par type</h3><div class=\"rp-stats\">" + dt.map(function (k) {
        return '<div class="rp-stat"><b>' + esc(nb(d.demandes_par_type[k])) + "</b><span>" + esc(DEMANDES[k] || k) + "</span></div>";
      }).join("") + "</div>";
    }
    var pl = Array.isArray(d.plus_longs) ? d.plus_longs : [];
    if (pl.length) {
      html += "<h3>Délais les plus longs</h3><div class=\"rp-list\">" + pl.map(function (p) {
        return episodeItem(p, '<span class="rp-badge rp-g0">' + esc(fmtDur(p.delai_s)) + "</span>");
      }).join("") + "</div>";
    }
    el.innerHTML = html;
  }
  function delaisTable(obj, keys, labels) {
    return '<div class="rp-table-wrap"><table class="rp-table"><thead><tr><th>Étape</th><th class="num">Cas</th><th class="num">Médiane</th><th class="num">90 % sous</th><th></th></tr></thead><tbody>' +
      keys.map(function (k) {
        var v = obj[k] || {};
        return "<tr><td>" + esc((labels && labels[k]) || etapeLabel(k)) + '</td><td class="num">' + esc(nb(v.n)) + '</td><td class="num">' +
          esc(isNum(v.median_s) ? fmtDur(v.median_s) : "non publié") + '</td><td class="num">' + esc(isNum(v.p90_s) ? fmtDur(v.p90_s) : "non publié") +
          '</td><td class="rp-sub">' + esc(v.note || "") + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  // ---------------------------------------------------------------- procedures
  function renderProcedures(an) {
    var el = $("rp-procedures");
    var pr = an && an.procedures;
    if (!pr) { el.innerHTML = NA; return; }
    var list = Array.isArray(pr.par_procedure) ? pr.par_procedure : [];
    var html = '<p class="rp-note">Lecture seule. Les écarts au wiki sont des propositions ; seules celles au statut validé pourront être reprises dans le wiki.</p>';
    html += list.map(function (p) {
      var w = p.wiki || {};
      var ec = p.ecarts;
      var body = "";
      if (Array.isArray(p.consignes_observees) && p.consignes_observees.length) {
        body += "<h3>Consignes observées " + PROP + "</h3><ul>" + p.consignes_observees.map(function (c) {
          return "<li>" + esc(c.consigne) + (isNum(c.occurrences) ? ' <span class="rp-sub">(' + esc(nb(c.occurrences)) + ")</span>" : "") + "</li>";
        }).join("") + "</ul>";
      }
      if (ec) {
        body += "<h3>Écarts au wiki " + statutBadge(ec.statut) + "</h3>";
        body += '<div class="rp-sub">' + PROP + 'Appliquées (prévues au wiki)</div>' + propList(ec.appliquees);
        body += '<div class="rp-sub">' + PROP + 'Absentes du wiki</div>' + propList(ec.absentes_du_wiki);
        if (ec.proposition) body += propText(ec.proposition);
      } else {
        body += '<p class="rp-note">Écarts au wiki : indisponibles.</p>';
      }
      var ex = Array.isArray(p.exemples) ? p.exemples : [];
      if (ex.length) body += "<h3>Exemples (" + esc(nb(ex.length)) + ')</h3><div class="rp-list">' + ex.map(function (e) { return episodeItem(e); }).join("") + "</div>";
      return '<details class="rp-proc"><summary><span class="rp-code">' + esc(w.code || "?") + "</span><span>" + esc(w.titre || "") +
        '</span><span class="rp-sub">' + esc(nb(p.episodes)) + " épisodes</span>" + (ec ? statutBadge(ec.statut) : "") +
        '</summary><div class="rp-proc-body">' + body + "</div></details>";
    }).join("");
    var hp = pr.hors_procedure;
    if (hp) {
      html += "<h3>Hors procédure (" + esc(nb(hp.episodes)) + " épisodes)</h3>";
      var co = Array.isArray(hp.consignes_observees) ? hp.consignes_observees : [];
      html += co.length ? '<div class="rp-sub">' + PROP + 'Consignes observées</div><ul class="rp-sub">' + co.map(function (c) {
        return "<li>" + esc(c.consigne) + (isNum(c.occurrences) ? " (" + esc(nb(c.occurrences)) + ")" : "") + "</li>";
      }).join("") + "</ul>" : '<p class="rp-note">Aucune consigne observée.</p>';
    }
    el.innerHTML = html;
  }

  // ---------------------------------------------------------------- temps forts
  function renderTempsForts(an) {
    var el = $("rp-tempsforts");
    var tf = an && an.temps_forts;
    if (!Array.isArray(tf)) { el.innerHTML = NA; return; }
    if (!tf.length) { el.innerHTML = '<p class="rp-note">Aucun temps fort.</p>'; return; }
    el.innerHTML = tf.map(function (t) {
      var eps = Array.isArray(t.episodes) ? t.episodes : [];
      return '<div class="rp-tf"><div class="rp-tf-head">' + PROP + "<strong>" + esc(t.titre || "") + '</strong><span class="rp-sub">' +
        esc(hm(t.debut)) + " - " + esc(hmOnly(t.fin)) + (isNum(t.score) ? " - score " + esc(String(t.score).replace(".", ",")) : "") + "</span></div>" +
        propText(t.resume) + (eps.length ? '<div class="rp-list">' + eps.map(function (e) { return episodeItem(e); }).join("") + "</div>" : "") + "</div>";
    }).join("");
  }

  // ---------------------------------------------------------------- secours
  function renderSecours(ms) {
    destroyChart("secours");
    var el = $("rp-secours");
    var badge = $("rp-secours-badge");
    if (!ms) { el.innerHTML = NA; badge.innerHTML = ""; return; }
    var verif = ms.precision && ms.precision.verifiee === true;
    badge.innerHTML = verif ? '<span class="rp-badge rp-st-valide">vérifiés</span>' : '<span class="rp-badge rp-unverified">chiffres non vérifiés</span>';
    var stats = [
      ["episodes", "épisodes radio MED SPEC"], ["interventions", "interventions"],
      ["interventions_avec_evacuation", "avec évacuation"], ["unites_engagees", "unités engagées"],
      ["interventions_par_unite_max", "interventions max par unité"]
    ];
    var html = '<p class="rp-note">Chiffres seuls : aucun échange, texte ni audio MED SPEC dans Cockpit.</p><div class="rp-stats">' + stats.map(function (s) {
      return '<div class="rp-stat"><b>' + esc(nb(ms[s[0]])) + "</b><span>" + esc(s[1]) + "</span></div>";
    }).join("") + "</div>";
    var dk = ms.delais && typeof ms.delais === "object" ? Object.keys(ms.delais) : [];
    if (dk.length) {
      html += "<h3>Délais</h3>" + delaisTable(ms.delais, dk, { immobilisation_unite: "immobilisation d'une unité" });
    }
    var pk = ms.problemes && typeof ms.problemes === "object" ? Object.keys(ms.problemes) : [];
    if (pk.length) {
      html += "<h3>Problèmes relevés</h3><ul class=\"rp-sub\">" + pk.map(function (k) {
        return "<li>" + esc(PROBLEMES[k] || k.replace(/_/g, " ")) + " : " + esc(nb(ms.problemes[k])) + "</li>";
      }).join("") + "</ul>";
    }
    var ih = ms.interventions_par_heure && typeof ms.interventions_par_heure === "object" ? Object.keys(ms.interventions_par_heure).sort() : [];
    if (ih.length) html += '<h3>Interventions par heure</h3><div class="rp-chart-small"><canvas id="rp-secours-chart"></canvas></div>';
    if (ms.methode) html += '<p class="rp-note">Méthode : ' + esc(ms.methode) + "</p>";
    if (ms.precision) {
      var p = ms.precision;
      var txt = verif && isNum(p.taux) ? "Précision vérifiée à l'écoute : " + Math.round(p.taux * 100) + " % (" + nb(p.justes) + " / " + nb(p.echantillon) + ")." : "";
      if (txt || p.note) html += '<p class="rp-note">' + esc(txt) + (p.note ? " " + esc(p.note) : "") + "</p>";
    }
    el.innerHTML = html;
    if (ih.length && typeof Chart !== "undefined") {
      state.charts.secours = new Chart($("rp-secours-chart"), {
        type: "bar",
        data: { labels: ih.map(hm), datasets: [{ label: "Interventions", data: ih.map(function (k) { return ms.interventions_par_heure[k]; }), backgroundColor: "rgba(13, 148, 136, .7)" }] },
        options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false } },
          scales: { x: { ticks: { maxRotation: 0, autoSkip: true, font: { size: 10 } }, grid: { display: false } }, y: { beginAtZero: true, ticks: { precision: 0 } } } }
      });
    }
  }

  // ---------------------------------------------------------------- RETEX
  function renderRetex(rx) {
    var el = $("rp-retex");
    if (!rx) { el.innerHTML = NA; return; }
    var html = '<div class="rp-retex">';
    if (rx.synthese) html += "<h3>Synthèse</h3><p>" + PROP + esc(rx.synthese) + "</p>";
    [["points_forts", "Points forts"], ["points_amelioration", "Points d'amélioration"], ["recommandations", "Recommandations"]].forEach(function (s) {
      if (Array.isArray(rx[s[0]]) && rx[s[0]].length) html += "<h3>" + esc(s[1]) + " " + PROP + "</h3>" + propList(rx[s[0]]);
    });
    if (rx.redige_par) html += '<p class="rp-note">Rédigé par : ' + esc(rx.redige_par) + "</p>";
    el.innerHTML = html + "</div>";
  }

  // ---------------------------------------------------------------- extraits
  function openExtraits(k) {
    var reg = state.txReg[k];
    if (!reg) return;
    var ids = reg.ids.slice(0, MAX_IDS);
    var drawer = $("rp-drawer");
    var body = $("rp-drawer-body");
    $("rp-drawer-title").textContent = reg.titre;
    $("rp-drawer-sub").textContent = reg.ids.length + " échange" + (reg.ids.length > 1 ? "s" : "") + " cité" + (reg.ids.length > 1 ? "s" : "") +
      (reg.ids.length > MAX_IDS ? " (les " + MAX_IDS + " premiers chargés)" : "");
    body.innerHTML = '<p class="rp-note">Chargement...</p>';
    drawer.hidden = false;
    var token = {};
    state.drawerToken = token;
    getJSON("/api/radio/echanges?ids=" + encodeURIComponent(ids.join(","))).then(function (items) {
      if (state.drawerToken !== token) return;
      items = Array.isArray(items) ? items : [];
      var manquants = ids.length - items.length;
      body.innerHTML = "";
      if (manquants > 0) {
        var n = document.createElement("p");
        n.className = "rp-note";
        n.textContent = manquants + " échange" + (manquants > 1 ? "s" : "") + " non affiché" + (manquants > 1 ? "s" : "") + " (illisible, hors droits ou canal exclu).";
        body.appendChild(n);
      }
      if (!items.length) {
        var e = document.createElement("p");
        e.className = "rp-na";
        e.textContent = "Aucun échange disponible.";
        body.appendChild(e);
        return;
      }
      items.forEach(function (tx) { body.appendChild(txRow(tx)); });
    }).catch(function (err) {
      if (state.drawerToken !== token) return;
      body.innerHTML = '<div class="rp-alert is-error">Échanges indisponibles (' + esc(err.message) + ").</div>";
    });
  }
  function txRow(tx) {
    var row = document.createElement("div");
    row.className = "rp-tx";
    var dt = (tx.date ? hm(tx.date + " " + (tx.heure || "")) : (tx.heure || ""));
    var sec = /:(\d{2}):(\d{2})$/.exec(tx.heure || "");
    row.innerHTML = '<div class="rp-tx-head"><span class="rp-time">' + esc(dt) + (sec ? ":" + esc(sec[2]) : "") + '</span><span class="rp-chip">' + esc(tx.canal) +
      "</span>" + (tx.radio_id ? "<span>Radio " + esc(tx.radio_id) + "</span>" : "") + (isNum(tx.duree) ? "<span>" + esc(fmtDur(tx.duree)) + "</span>" : "") +
      (tx.rattache_fiche ? '<span class="rp-badge rp-g1">rattaché à une fiche</span>' : '<span class="rp-badge rp-g0">sans fiche</span>') + "</div>" +
      '<div class="rp-tx-text"></div>';
    row.querySelector(".rp-tx-text").textContent = tx.texte || "(transcription vide)";
    if (tx.audio) {
      var audio = document.createElement("audio");
      audio.controls = true;
      audio.preload = "none";
      audio.src = "/api/pcorg/radio/audio/" + encodeURIComponent(tx.id);
      audio.addEventListener("play", function () {
        Array.prototype.forEach.call($("rp-drawer-body").querySelectorAll("audio"), function (a) { if (a !== audio) a.pause(); });
      });
      row.appendChild(audio);
    }
    return row;
  }
  function closeDrawer() {
    state.drawerToken = null;
    Array.prototype.forEach.call($("rp-drawer-body").querySelectorAll("audio"), function (a) { a.pause(); });
    $("rp-drawer").hidden = true;
  }

  // ---------------------------------------------------------------- chargement
  function setMsg(kind, msg) {
    $("rp-msg").innerHTML = msg ? '<div class="rp-alert is-' + kind + '">' + esc(msg) + "</div>" : "";
  }
  function renderAll() {
    var d = state.data || { lot: null, analyses: {} };
    var a = d.analyses || {};
    var an = a["analyses.json"] || null;
    state.txReg = [];
    renderKpis(d.lot);
    renderFrise(an);
    renderCharge(an);
    renderSansFiche(an);
    renderSaturations(an);
    renderDelais(an);
    renderProcedures(an);
    renderTempsForts(an);
    renderSecours(a["medspec_agregats.json"] || null);
    renderRetex(a["retex_radio.json"] || null);
  }
  function load(event, year) {
    state.event = event;
    state.year = year;
    state.sfNature = "";
    state.sfGravite = "";
    closeDrawer();
    setMsg("info", "Chargement...");
    var u = new URL(window.location.href);
    u.searchParams.set("event", event);
    u.searchParams.set("year", String(year));
    window.history.replaceState(null, "", u.pathname + u.search);
    // Garde de course : seule la derniere edition demandee est rendue
    var token = {};
    state.loadToken = token;
    return getJSON("/api/radio/edition?event=" + encodeURIComponent(event) + "&year=" + encodeURIComponent(year)).then(function (data) {
      if (state.loadToken !== token) return;
      state.data = data;
      setMsg("", "");
      renderAll();
    }).catch(function (err) {
      if (state.loadToken !== token) return;
      state.data = null;
      setMsg("error", err.status === 404 ? "Aucun lot radio importé pour " + event + " " + year + "." : "Chargement impossible (" + err.message + ").");
      renderAll();
    });
  }
  function init() {
    var sel = $("rp-edition");
    var qs = new URLSearchParams(window.location.search);
    var qEvent = qs.get("event") || "";
    var qYear = parseInt(qs.get("year") || "", 10);
    getJSON("/api/radio/editions").then(function (eds) {
      eds = Array.isArray(eds) ? eds : [];
      sel.innerHTML = eds.map(function (e, i) {
        return '<option value="' + i + '">' + esc(e.event) + " " + esc(e.year) + "</option>";
      }).join("");
      if (!eds.length) {
        sel.innerHTML = "<option>Aucune épreuve</option>";
        sel.disabled = true;
        setMsg("info", "Aucun lot radio importé. L'import se fait depuis Admin > Import radio.");
        renderAll();
        return;
      }
      var idx = 0;
      eds.forEach(function (e, i) { if (e.event === qEvent && e.year === qYear) idx = i; });
      if (qEvent && !(eds[idx].event === qEvent && eds[idx].year === qYear)) {
        // epreuve demandee sans analyses courantes : on tente quand meme (lot seul)
        load(qEvent, qYear);
        sel.value = "";
      } else {
        sel.value = String(idx);
        load(eds[idx].event, eds[idx].year);
      }
      sel.addEventListener("change", function () {
        var e = eds[Number(sel.value)];
        if (e) load(e.event, e.year);
      });
    }).catch(function (err) {
      setMsg("error", "Liste des épreuves indisponible (" + err.message + ").");
    });

    $("rp-tabs").addEventListener("click", function (ev) {
      var b = ev.target.closest(".rp-tab");
      if (!b) return;
      Array.prototype.forEach.call(document.querySelectorAll(".rp-tab"), function (t) {
        t.classList.toggle("is-active", t === b);
        t.setAttribute("aria-selected", t === b ? "true" : "false");
      });
      Array.prototype.forEach.call(document.querySelectorAll(".rp-tabpane"), function (p) { p.hidden = p.getAttribute("data-pane") !== b.getAttribute("data-tab"); });
    });
    $("rp-main").addEventListener("click", function (ev) {
      var it = ev.target.closest("[data-tx]");
      if (it) openExtraits(Number(it.getAttribute("data-tx")));
    });
    $("rp-main").addEventListener("keydown", function (ev) {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      var it = ev.target.closest("[data-tx]");
      if (it) { ev.preventDefault(); openExtraits(Number(it.getAttribute("data-tx"))); }
    });
    $("rp-drawer-close").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !$("rp-drawer").hidden) closeDrawer(); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
