/* Import des lots radio (/admin/radio) : envoi par morceaux, simulation, application. */
(function () {
  "use strict";
  var API = "/api/admin/radio";
  var CHUNK = 8 * 1024 * 1024;
  var SHA_MAX = 1024 * 1024 * 1024;
  var jobId = null;
  var $ = function (id) { return document.getElementById(id); };

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return (m && m.content) || "";
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function status(kind, msg) {
    $("rd-status").innerHTML = msg ? '<div class="rd-alert is-' + kind + '">' + esc(msg) + "</div>" : "";
  }
  function call(method, path, body, raw) {
    var headers = { "Accept": "application/json" };
    if (method !== "GET") headers["X-CSRFToken"] = csrf();
    if (body !== undefined) headers["Content-Type"] = raw ? "application/octet-stream" : "application/json";
    return fetch(API + path, {
      method: method, credentials: "same-origin", headers: headers,
      body: body === undefined ? undefined : (raw ? body : JSON.stringify(body)),
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) {
          var e = new Error(j.detail || j.error || ("HTTP " + r.status));
          e.code = j.error;
          throw e;
        }
        return j;
      });
    });
  }
  function hex(buf) {
    return Array.prototype.map.call(new Uint8Array(buf), function (b) {
      return ("0" + b.toString(16)).slice(-2);
    }).join("");
  }
  function sha256(file) {
    if (file.size > SHA_MAX || !window.crypto || !crypto.subtle) return Promise.resolve("");
    return file.arrayBuffer().then(function (b) { return crypto.subtle.digest("SHA-256", b); }).then(hex);
  }

  function upload(file) {
    $("rd-sim").hidden = true;
    $("rd-barwrap").hidden = false;
    $("rd-bar").style.width = "0";
    status("ok", "Calcul de l'empreinte...");
    var token, nb;
    sha256(file).then(function (sha) {
      return call("POST", "/upload/start", { taille: file.size, sha256: sha, nom: file.name });
    }).then(function (r) {
      token = r.token; nb = r.nb_chunks;
      var i = 0;
      function next() {
        if (i >= nb) return Promise.resolve();
        var blob = file.slice(i * CHUNK, Math.min(file.size, (i + 1) * CHUNK));
        return call("POST", "/upload/" + token + "/chunk?index=" + i, blob, true).then(function () {
          i += 1;
          $("rd-bar").style.width = Math.round(100 * i / nb) + "%";
          status("ok", "Envoi : morceau " + i + " / " + nb);
          return next();
        });
      }
      return next();
    }).then(function () {
      return call("POST", "/upload/" + token + "/finish", {});
    }).then(function (r) {
      jobId = r.job;
      status("ok", "Verification du lot en cours...");
      poll();
    }).catch(function (e) {
      status("error", "Envoi refuse : " + e.message);
    });
  }

  function poll() {
    call("GET", "/job/" + jobId).then(function (j) {
      if (j.statut === "en_cours") { setTimeout(poll, 1500); return; }
      if (j.statut === "erreur") {
        status("error", "Lot refuse (" + ((j.erreur || {}).code || "?") + ") : " + ((j.erreur || {}).detail || ""));
        $("rd-sim").hidden = true;
        loadLots();
        return;
      }
      if (j.statut === "applique") {
        $("rd-sim").hidden = true;
        var r = j.rapport || {};
        status("ok", "Lot applique : " + (r.echanges_ecrits || 0) + " echanges, " + (r.audio_copies || 0) +
          " audios copies, " + (r.fiches_ecrites || 0) + " fiches liees, " + (r.analyses_inserees || 0) + " analyses.");
        loadLots();
        return;
      }
      status("", "");
      showSim(j.simulation || {});
    }).catch(function (e) { status("error", e.message); });
  }

  function row(k, v) { return "<tr><th>" + esc(k) + "</th><td>" + v + "</td></tr>"; }
  function showSim(s) {
    var e = s.echanges || {}, f = s.fiches || {}, l = s.liens || {}, a = s.audio || {};
    var h = '<table class="rd-table">';
    h += row("Epreuve", esc(s.event) + " " + esc(s.year) + " (lot v" + esc(s.version) + ")");
    h += row("Periode", esc(JSON.stringify(s.periode)));
    h += row("Expiration des donnees", esc(s.expire_at));
    h += row("Echanges", esc(e.total) + " (" + esc(e.rattaches) + " rattaches, " + esc(e.cites_seulement) +
      " cites seulement, " + esc(e.nouveaux) + " nouveaux)");
    h += row("Fiches", esc(f.dans_lot) + " dans le lot, " + esc(f.trouvees) + " trouvees, " +
      esc(f.nb_introuvables) + " introuvables, " + esc(f.hors_epreuve) + " hors epreuve");
    h += row("Liens a ecrire", esc(l.a_ecrire) + " (" + esc(l.ecartes) + " ecartes)");
    function warn(n, txt) {
      return n > 0 ? '<span class="rd-alert is-warn" style="display:inline-block;margin:0;padding:2px 8px"><strong>' +
        esc(n) + "</strong> " + txt + "</span>" : esc(n == null ? "indisponible" : n);
    }
    h += row("Liens automatiques retires", warn(l.auto_retires, "liens automatiques existants seront remplaces"));
    h += row("Fiches videes de leurs liens auto", warn(f.videes, "fiches n'auront plus aucun lien automatique"));
    h += row("Audio", esc(a.total) + " fichiers, " + esc(a.nouveaux) + " nouveaux, " + esc(a.deja_presents) + " deja presents");
    var an = s.analyses || {}, ex = s.expurge || {};
    Object.keys(an).forEach(function (n) {
      var txt = an[n] === "presente" ? "presente" : '<span class="rd-na">indisponible</span>';
      if (an[n] === "presente" && n in ex) txt += ex[n] ? " - expurgee (envoyable a Claude)" : " - non expurgee";
      h += row(n, txt);
    });
    h += row("MED SPEC", s.medspec_verifiee === true ? "verifies" :
      '<span class="rd-na">non verifies</span>');
    h += "</table>";
    if (s.sans_echeance) {
      h += '<div class="rd-alert is-warn">' + esc(s.sans_echeance) + " echanges sans echeance en base.</div>";
    }
    $("rd-sim-body").innerHTML = h;
    $("rd-sim").hidden = false;
  }

  function loadLots() {
    call("GET", "/lots").then(function (r) {
      var t = '<tr><th>Epreuve</th><th>Version</th><th>Echanges</th><th>Importe le</th><th>Par</th>' +
        "<th>Echeance (purge)</th></tr>";
      (r.lots || []).forEach(function (d) {
        t += "<tr><td>" + esc(d.event) + " " + esc(d.year) + "</td><td>" + esc(d.version) + "</td><td>" +
          esc(d.echanges == null ? "indisponible" : d.echanges) + "</td><td>" + esc(d.imported_at) +
          "</td><td>" + esc(d.imported_by) + "</td><td>" +
          esc(d.expire_at == null ? "indisponible" : d.expire_at) + "</td></tr>";
      });
      if (!(r.lots || []).length) t += '<tr><td colspan="6">Aucun lot importe.</td></tr>';
      $("rd-lots").innerHTML = t;
      var w = $("rd-sans-echeance");
      if (r.sans_echeance) {
        w.textContent = r.sans_echeance + " echanges sans echeance (aucune purge possible tant qu'un lot ne les rattrape pas).";
        w.hidden = false;
      } else { w.hidden = true; }
    }).catch(function (e) { status("error", e.message); });
  }

  $("rd-file").addEventListener("change", function (ev) {
    if (ev.target.files[0]) upload(ev.target.files[0]);
  });
  var drop = $("rd-drop");
  ["dragenter", "dragover"].forEach(function (n) {
    drop.addEventListener(n, function (ev) { ev.preventDefault(); drop.classList.add("is-over"); });
  });
  ["dragleave", "drop"].forEach(function (n) {
    drop.addEventListener(n, function (ev) { ev.preventDefault(); drop.classList.remove("is-over"); });
  });
  drop.addEventListener("drop", function (ev) {
    var f = ev.dataTransfer && ev.dataTransfer.files[0];
    if (f) upload(f);
  });
  $("rd-apply").addEventListener("click", function () {
    $("rd-apply").disabled = true;
    call("POST", "/job/" + jobId + "/apply", {}).then(function () {
      status("ok", "Application en cours...");
      $("rd-sim").hidden = true;
      poll();
    }).catch(function (e) { status("error", e.message); })
      .then(function () { $("rd-apply").disabled = false; });
  });
  $("rd-abandon").addEventListener("click", function () {
    call("POST", "/job/" + jobId + "/abandon", {}).then(function () {
      $("rd-sim").hidden = true;
      status("ok", "Lot abandonne, fichier supprime.");
    }).catch(function (e) { status("error", e.message); });
  });
  loadLots();
})();
