/* Administration du module Formation (/admin/formation).
   Onglets Candidats, Campagne, Resultats, Reglages. Toute ecriture envoie
   X-CSRFToken (balise meta csrf-token). Aucun innerHTML sur une donnee : les
   textes passent par el() / textContent. */
(function () {
  "use strict";

  var API = "/api/formation/admin";
  var EPREUVES = ["radio", "appel", "mc", "patrouilles", "acces", "logique", "situations"];
  var NOMS = {radio: "Radio", appel: "Appel 38 17", mc: "Main courante", patrouilles: "Patrouilles",
              acces: "Accès", logique: "Logique", situations: "Mises en situation"};
  var COURTS = {radio: "Radio", appel: "3817", mc: "MC", patrouilles: "Patr.", acces: "Accès",
                logique: "Log.", situations: "Sit."};
  var STATUTS = {non_commence: "Non commencé", en_cours: "En cours", terminee: "Terminé",
                 interrompue: "Interrompu", reinitialisee: "Réinitialisée"};
  var ETATS_EP = {a_faire: "À faire", en_cours: "En cours", terminee: "Terminée", abandonnee: "Abandonnée",
                  passee: "Passée (compte test)"};
  var ERREURS = {
    reply_to_vide: "Renseignez le Reply-To dans les réglages avant d'envoyer.",
    contact_rgpd_vide: "Renseignez le contact RGPD dans les réglages avant d'envoyer.",
    adresse_invalide: "Adresse e-mail invalide.",
    smtp: "Le relais SMTP a refusé l'envoi.",
    confirmation_requise: "Confirmation manquante.",
    cible_inconnue: "Cible inconnue.",
    session_expiree: "Session expirée, rechargez la page.",
    gabarit_invalide: "Objet et corps obligatoires.",
    motif_requis: "Le motif est obligatoire.",
    aucune_tentative: "Aucune tentative à réinitialiser.",
    fichier_illisible: "Fichier illisible : un export .xlsx de Forms est attendu.",
    fichier_manquant: "Choisissez un fichier.",
    champ_inconnu: "Champ inconnu.",
    ouverture_invalide: "Date d'ouverture invalide.",
    fermeture_invalide: "Date de fermeture invalide.",
    fermeture_avant_ouverture: "La fermeture doit être postérieure à l'ouverture.",
    coef_invalide: "Le coefficient doit être compris entre 1 et 3.",
    ponderations_invalides: "Pondérations : nombres positifs ou nuls, au moins une non nulle.",
    reply_to_invalide: "Reply-To : adresse invalide.",
    contact_rgpd_invalide: "Contact RGPD : adresse invalide.",
    expediteur_invalide: "Nom d'expéditeur invalide (100 caractères, une ligne).",
    debit_invalide: "Délai entre deux e-mails : 0,5 s minimum, 60 s maximum.",
    csrf: "Session expirée : rechargez la page.",
    emails_vides: "Collez au moins une adresse e-mail.",
    decision_invalide: "Décision invalide.",
    creneau_inconnu: "Créneau inconnu : rechargez la page.",
    dispense: "Candidat validé d'office : il ne reçoit pas de décision.",
    seuils_invalides: "Seuils entre 0 et 100, le seuil complémentaire au plus égal à celui de la liste initiale.",
    creneaux_invalides: "Créneaux : libellé obligatoire (une ligne, 120 caractères), places entières de 1 à 10000, réserve entière de 0 à 10000.",
    creneau_utilise: "Un créneau attribué à un candidat ne peut pas être supprimé : changez d'abord le créneau de ses candidats.",
    gabarit_a_completer: "Le gabarit contient encore « [à compléter] » : complétez-le et enregistrez avant d'envoyer.",
    type_inconnu: "Type d'e-mail inconnu.",
    ordre_invalide: "Ordre de répartition inconnu.",
    appliquer_invalide: "Requête invalide.",
    complementaires_invalide: "Requête invalide.",
    aucun_creneau: "Aucun créneau : créez-les d'abord dans l'onglet Réglages.",
    voeu_inconnu: "Vœu de créneau inconnu.",
    horaires_invalides: "Créneaux : date au format AAAA-MM-JJ, heures HH:MM, heure de début avant l'heure de fin.",
    asker_invalide: "Créneaux : lieux Asker invalides (rechargez la page).",
    jeton_portail_absent: "Session portail introuvable : reconnectez-vous au portail pour parler à Asker.",
    alerte_introuvable: "Alerte introuvable : rechargez la page.",
    laissez_passer_inconnu: "Filtre de laissez-passer inconnu.",
    mobile_invalide: "Mobile invalide : 10 chiffres commençant par 0 (ou +33).",
    email_candidat: "Cette adresse est celle d'un vrai candidat : choisissez-en une autre pour le compte test.",
    compte_test_introuvable: "Compte test introuvable : rechargez la page.",
    amenagement_invalide: "Requête invalide.",
    nom_requis: "Prénom et nom obligatoires.",
    parcours_different: "Ce type d'e-mail ne correspond pas au parcours du compte test : changez d'abord son parcours.",
    sans_creneau: "Compte test sans créneau : choisissez-en un avant la convocation.",
    sans_laissez_passer: "Pas encore de laissez-passer Asker : « Synchroniser les comptes test avec Asker » d'abord.",
    nombre_invalide: "Nombre de candidats : entier de 1 à 1000.",
    email_existe: "Cette adresse est déjà dans la base : cherchez le candidat dans la liste."
  };
  // Laissez-passer Asker (laissez_passer.LIBELLES)
  var LP = {envoye: "Envoyé", confirme: "Confirmé", arrive: "Arrivé", desiste: "Désisté", retire: "Retiré",
            a_valider: "À valider dans Asker", refoule: "Refoulé", absent: "Absent", autre: "Autre état Asker"};
  var ORDRE_LP = ["a_valider", "envoye", "confirme", "arrive", "desiste", "refoule", "absent", "retire", "autre"];
  var ETATS_ASKER = {invitee: "laissez-passer envoyé, pas encore préparé", prete: "confirmé (préparation faite, QR débloqué)",
                     sur_site: "arrivé sur site", sortie: "arrivé puis sorti", desistee: "désisté",
                     retiree: "retiré", refoulee: "refoulé", absente: "absent"};
  var DECISIONS = {convoque: "Liste initiale", complementaire: "Liste complémentaire", non_retenu: "Non retenu"};
  var ORDRE_DECISION = ["dispense", "convoque", "complementaire", "non_retenu"];
  // Voeux de creneau du questionnaire (store.VOEUX) ; un creneau peut porter un des 5 premiers
  var VOEUX = {sam_matin: "Samedi 12 matin", sam_am: "Samedi 12 après-midi", dim_matin: "Dimanche 13 matin",
               dim_am: "Dimanche 13 après-midi", janvier: "Session de janvier", aucun: "Aucun autre créneau"};
  var VOEUX_COURTS = {sam_matin: "Sam. matin", sam_am: "Sam. a-m", dim_matin: "Dim. matin", dim_am: "Dim. a-m",
                      janvier: "Janvier", aucun: "Aucun"};
  var ORDRE_VOEU = ["sam_matin", "sam_am", "dim_matin", "dim_am", "janvier", "aucun"];
  var MOTIFS_NON_PLACE = {complet: "plus aucune place libre sur aucun créneau",
                          janvier_complet: "1er vœu janvier et créneaux de janvier complets (jamais placé d'office en décembre)"};
  var TYPES_EMAIL = {invitation: "Invitation au test", convocation: "Convocation",
                     complementaire: "Liste complémentaire", refus: "Refus"};

  // --- Outils -----------------------------------------------------------------

  function $(id) { return document.getElementById(id); }

  function el(tag, attrs, enfants) {
    var n = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        if (k === "class") n.className = v;
        else if (k === "text") n.textContent = v;
        else if (k.slice(0, 2) === "on") n.addEventListener(k.slice(2), v);
        else n.setAttribute(k, v === true ? "" : v);
      });
    }
    (enfants || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    });
    return n;
  }

  function vider(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }

  function icone(nom) { return el("span", {"class": "material-symbols-outlined", text: nom}); }

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute("content") : "";
  }

  function api(methode, chemin, corps, brut) {
    var opts = {method: methode, credentials: "same-origin", headers: {"Accept": "application/json"}};
    if (methode !== "GET") opts.headers["X-CSRFToken"] = csrf();
    if (brut) opts.body = brut;
    else if (corps !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(corps);
    }
    return fetch(API + chemin, opts).then(function (r) {
      var json = (r.headers.get("Content-Type") || "").indexOf("application/json") >= 0;
      if (r.redirected || (r.ok && !json)) {
        return {ok: false, error: "session_expiree", _status: r.status};
      }
      return r.json().catch(function () { return {ok: false, error: "http_" + r.status}; })
        .then(function (d) { d = d || {}; d._status = r.status; return d; });
    });
  }

  function message(d) {
    var code = d && (d.error || d.code);
    return ERREURS[code] || (d && (d.message || d.detail)) || ("Erreur" + (code ? " : " + code : ""));
  }

  function toast(type, texte) {
    if (typeof showToast === "function") showToast(type, texte);
  }

  function fmtDate(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d)) return "";
    return d.toLocaleString("fr-FR", {timeZone: "Europe/Paris", day: "2-digit", month: "2-digit",
                                      hour: "2-digit", minute: "2-digit"});
  }

  function fmtDuree(s) {
    if (s === null || s === undefined) return "";
    var m = Math.floor(s / 60), r = Math.round(s % 60);
    return m + " min " + (r < 10 ? "0" : "") + r;
  }

  function fmtNum(v) { return v === null || v === undefined ? "" : String(v).replace(".", ","); }

  function pill(statut) {
    return el("span", {"class": "fa-pill fa-st-" + statut, text: STATUTS[statut] || statut});
  }

  // Decision d'un candidat (ligne ou fiche) : « Validé d'office » prime
  function cleDecision(l) { return l.dispense ? "dispense" : (l.decision || null); }

  function etiquetteDecision(l) {
    var k = cleDecision(l);
    if (!k) return null;
    return el("span", {"class": "fa-dec fa-dec-" + k, text: k === "dispense" ? "Validé d'office" : DECISIONS[k]});
  }

  // « Sam. matin · Dim. a-m » (court) ou « 1er : ... · 2e : ... » (long)
  function texteVoeux(l, long) {
    var t = [];
    if (l.voeu1) t.push(long ? "1er : " + VOEUX[l.voeu1] : VOEUX_COURTS[l.voeu1]);
    if (l.voeu2) t.push(long ? "2e : " + VOEUX[l.voeu2] : VOEUX_COURTS[l.voeu2]);
    return t.join(" · ");
  }

  function pluriel(n, mot) { return n + " " + mot + (n > 1 ? "s" : ""); }

  // Laissez-passer : « — » sans laissez-passer
  function pastilleLP(code) {
    if (!code) return el("span", {"class": "fa-muted", text: "—"});
    return el("span", {"class": "fa-lp fa-lp-" + code, text: LP[code] || code});
  }

  // --- Fenetre modale -----------------------------------------------------------

  function modale(titre, contenu, libelleOk, classeOk) {
    return new Promise(function (resolve) {
      $("fa-m-titre").textContent = titre;
      var corps = vider($("fa-m-corps"));
      corps.appendChild(contenu);
      var ok = $("fa-m-ok"), annuler = $("fa-m-annuler");
      ok.textContent = libelleOk || "Confirmer";
      ok.className = "fa-btn " + (classeOk || "fa-primary");
      $("fa-modal").hidden = false;
      var focus = contenu.querySelector("textarea,input");
      (focus || ok).focus();
      function fin(v) {
        $("fa-modal").hidden = true;
        ok.removeEventListener("click", surOk);
        annuler.removeEventListener("click", surAnnuler);
        document.removeEventListener("keydown", surTouche);
        resolve(v);
      }
      function surOk() { fin(true); }
      function surAnnuler() { fin(false); }
      function surTouche(e) { if (e.key === "Escape") fin(false); }
      ok.addEventListener("click", surOk);
      annuler.addEventListener("click", surAnnuler);
      document.addEventListener("keydown", surTouche);
    });
  }

  // --- Onglets ----------------------------------------------------------------------

  var ongletCourant = "candidats";

  function ouvrirOnglet(nom) {
    ongletCourant = nom;
    document.querySelectorAll(".fa-tab").forEach(function (b) {
      var actif = b.getAttribute("data-tab") === nom;
      b.classList.toggle("is-active", actif);
      b.setAttribute("aria-selected", actif ? "true" : "false");
    });
    document.querySelectorAll(".fa-panel").forEach(function (p) {
      p.hidden = p.getAttribute("data-panel") !== nom;
    });
    try { history.replaceState(null, "", "#" + nom); } catch (e) { /* sans effet */ }
    if (nom === "candidats") { chargerCandidats(); chargerAsker(); chargerComptesTest(); }
    if (nom === "campagne") { chargerGabarit(); chargerEtat(); }
    if (nom === "resultats") chargerStats();
    if (nom === "reglages") chargerReglages();
  }

  // --- Bandeau de purge ----------------------------------------------------------------

  function chargerBandeau() {
    api("GET", "/etat").then(function (d) {
      var b = $("fa-purge");
      if (d.ok && d.purge && d.purge.rappel) {
        vider(b).appendChild(icone("delete_forever"));
        b.appendChild(el("span", {text: "Rappel : toutes les données du module (candidats, tentatives, envois, " +
          "journal) doivent être supprimées le 30/01/2027, après la sélection. La purge est manuelle."}));
        b.hidden = false;
      } else {
        b.hidden = true;
      }
    });
  }

  // --- Candidats ---------------------------------------------------------------------------

  var lignes = [];
  var tri = {cle: "nom", sens: 1};
  var ouvert = null;
  var COLONNES = [
    {cle: "forms_id", titre: "Id Forms", num: true},
    {cle: "nom", titre: "Nom"},
    {cle: "prenom", titre: "Prénom"},
    {cle: "email", titre: "E-mail"},
    {cle: "statut", titre: "Statut"},
    {cle: "debut", titre: "Début"},
    {cle: "duree_s", titre: "Durée", num: true}
  ].concat(EPREUVES.map(function (e) { return {cle: "s_" + e, titre: COURTS[e], num: true, ep: e}; }))
   .concat([
    {cle: "global", titre: "Test", num: true},
    {cle: "dossier", titre: "Dossier", num: true},
    {cle: "final", titre: "Final", num: true},
    {cle: "decision", titre: "Décision"},
    {cle: "creneau", titre: "Créneau"},
    {cle: "laissez_passer", titre: "Laissez-passer"},
    {cle: "voeux", titre: "Vœux"},
    {cle: "amenagement", titre: "Amén."},
    {cle: "reprises", titre: "Repr.", num: true},
    {cle: "drapeaux", titre: "Drapeaux"},
    {cle: "dernier_envoi", titre: "Dernier envoi"}
  ]);

  function valeurTri(l, cle) {
    if (cle.slice(0, 2) === "s_") return l.scores[cle.slice(2)];
    if (cle === "drapeaux") return l.drapeaux.length;
    if (cle === "dernier_envoi") return l.dernier_envoi ? l.dernier_envoi.date : null;
    if (cle === "statut") return Object.keys(STATUTS).indexOf(l.statut);
    if (cle === "decision") { var k = cleDecision(l); return k ? ORDRE_DECISION.indexOf(k) : null; }
    if (cle === "voeux") return l.voeu1 ? ORDRE_VOEU.indexOf(l.voeu1) * 10 + (l.voeu2 ? ORDRE_VOEU.indexOf(l.voeu2) : 9) : null;
    if (cle === "laissez_passer") return l.laissez_passer ? ORDRE_LP.indexOf(l.laissez_passer) : null;
    if (cle === "creneau") return l.creneau_libelle || (l.decision === "convoque" && !l.dispense ? "~" : null);
    return l[cle];
  }

  function trier() {
    var c = tri.cle, s = tri.sens;
    lignes.sort(function (a, b) {
      var x = valeurTri(a, c), y = valeurTri(b, c);
      var vx = x === null || x === undefined || x === "", vy = y === null || y === undefined || y === "";
      if (vx && vy) return 0;
      if (vx) return 1;
      if (vy) return -1;
      if (typeof x === "string" && typeof y === "string") return s * x.localeCompare(y, "fr");
      return s * (x < y ? -1 : x > y ? 1 : 0);
    });
  }

  function entete() {
    var tr = vider($("fa-thead"));
    COLONNES.forEach(function (c) {
      var th = el("th", {"class": (c.num ? "fa-num " : "") + (tri.cle === c.cle ? "is-sorted" : ""),
                         title: c.ep ? NOMS[c.ep] : null, scope: "col",
                         "aria-sort": tri.cle === c.cle ? (tri.sens > 0 ? "ascending" : "descending") : null},
                  [c.titre + (tri.cle === c.cle ? (tri.sens > 0 ? " ▲" : " ▼") : "")]);
      th.addEventListener("click", function () {
        tri = {cle: c.cle, sens: tri.cle === c.cle ? -tri.sens : 1};
        trier(); entete(); corpsTableau();
      });
      tr.appendChild(th);
    });
  }

  function cellule(l, c) {
    if (c.ep) return el("td", {"class": "fa-num", text: fmtNum(l.scores[c.ep])});
    switch (c.cle) {
      case "statut": return el("td", null, [pill(l.statut), l.fictif ? el("span", {"class": "fa-tag", text: "fictif"}) : null,
        l.mobile_douteux ? el("span", {"class": "fa-tag fa-tag-alerte", text: "mobile à vérifier"}) : null]);
      case "debut": return el("td", {text: fmtDate(l.debut)});
      case "duree_s": return el("td", {"class": "fa-num", text: fmtDuree(l.duree_s)});
      case "global": return el("td", {"class": "fa-num", text: fmtNum(l.global)});
      case "dossier": return el("td", {"class": "fa-num", text: fmtNum(l.dossier)});
      case "final": return el("td", {"class": "fa-num fa-fort", text: fmtNum(l.final)});
      case "decision": return el("td", null, [etiquetteDecision(l)]);
      case "creneau":
        if (l.creneau_libelle) return el("td", null, [
          el("span", {text: (l.decision === "complementaire" ? "Réserve : " : "") + l.creneau_libelle}),
          l.creneau_force ? el("span", {"class": "fa-tag fa-tag-alerte", text: "hors vœux",
            title: "Placé d'office par la répartition, hors de ses vœux : à prévenir"}) : null]);
        return el("td", null, [l.decision === "convoque" && !l.dispense
          ? el("span", {"class": "fa-tag fa-tag-alerte", text: "sans créneau"}) : null]);
      case "laissez_passer": return el("td", null, [pastilleLP(l.laissez_passer)]);
      case "voeux": return el("td", {text: texteVoeux(l, false), title: texteVoeux(l, true) || null});
      case "amenagement": return el("td", {text: l.amenagement ? "oui" + (l.coef && l.coef !== 1 ? " (x" + fmtNum(l.coef) + ")" : "") : ""});
      case "reprises": return el("td", {"class": "fa-num", text: l.reprises ? String(l.reprises) : ""});
      case "drapeaux":
        return el("td", null, l.drapeaux.map(function (d) { return el("span", {"class": "fa-flag", text: d}); }));
      case "dernier_envoi":
        var e = l.dernier_envoi;
        return el("td", {text: e ? e.type + " " + (e.statut || "") + " " + fmtDate(e.date) : ""});
      default:
        return el("td", {"class": c.num ? "fa-num" : null, text: l[c.cle] === null || l[c.cle] === undefined ? "" : String(l[c.cle])});
    }
  }

  function corpsTableau() {
    var tb = vider($("fa-tbody"));
    if (!lignes.length) {
      tb.appendChild(el("tr", null, [el("td", {"class": "fa-vide", colspan: COLONNES.length, text: "Aucun candidat."})]));
    }
    lignes.forEach(function (l) {
      var tr = el("tr", {"class": ouvert === l.id ? "is-open" : null, tabindex: "0"});
      COLONNES.forEach(function (c) { tr.appendChild(cellule(l, c)); });
      tr.addEventListener("click", function () { ouvrirDetail(l.id); });
      tr.addEventListener("keydown", function (e) { if (e.key === "Enter") ouvrirDetail(l.id); });
      tb.appendChild(tr);
    });
    $("fa-compte").textContent = lignes.length + " candidat" + (lignes.length > 1 ? "s" : "");
  }

  var requeteCandidats = 0;
  function chargerCandidats() {
    var p = new URLSearchParams();
    if ($("fa-f-statut").value) p.set("statut", $("fa-f-statut").value);
    if ($("fa-f-decision").value) p.set("decision", $("fa-f-decision").value);
    if ($("fa-f-lp").value) p.set("laissez_passer", $("fa-f-lp").value);
    if ($("fa-f-q").value.trim()) p.set("q", $("fa-f-q").value.trim());
    if ($("fa-f-fictifs").checked) p.set("fictifs", "1");
    var n = ++requeteCandidats;
    return api("GET", "/candidats?" + p.toString()).then(function (d) {
      if (n !== requeteCandidats) return;
      if (!d.ok) { toast("error", message(d)); return; }
      lignes = d.candidats;
      trier(); entete(); corpsTableau();
    });
  }

  // --- Import ------------------------------------------------------------------------------

  function listeRapport(titre, items, rendu) {
    if (!items || !items.length) return null;
    return el("div", null, [el("b", {text: titre + " (" + items.length + ")"}),
      el("ul", null, items.map(function (x) { return el("li", {text: rendu(x)}); }))]);
  }

  function resumeVoeux(n) {
    var t = ORDRE_VOEU.filter(function (k) { return n && n[k]; }).map(function (k) { return VOEUX_COURTS[k] + " " + n[k]; });
    return t.length ? t.join(", ") : "aucun";
  }

  function afficherRapport(r) {
    var z = vider($("fa-import-rapport"));
    z.appendChild(el("div", {"class": "fa-rapport"}, [
      el("div", {"class": "fa-kpis"}, [
        kpi(r.lignes, "lignes lues"), kpi(r.crees, "créés"), kpi(r.mis_a_jour, "mis à jour"),
        kpi(r.inchanges, "inchangés"), kpi(r.doublons.length, "doublons"),
        kpi(r.inexploitables.length, "inexploitables", r.inexploitables.length > 0),
        kpi((r.mobiles_douteux || []).length, "mobiles à vérifier", (r.mobiles_douteux || []).length > 0),
        r.voeux ? kpi(r.voeux.colonnes ? r.voeux.lus : null, r.voeux.colonnes ? "vœux de créneau lus"
          : "vœux : colonnes absentes du fichier", !r.voeux.colonnes) : null]),
      r.voeux && r.voeux.colonnes ? el("p", {"class": "fa-muted", text: "1er choix : " + resumeVoeux(r.voeux.voeu1) +
        ". 2e choix : " + resumeVoeux(r.voeux.voeu2) + "." +
        (r.voeux.inconnus ? " " + pluriel(r.voeux.inconnus, "réponse") + " non reconnue(s)." : "")}) : null,
      listeRapport("Mobiles illisibles (candidats importés ; corriger le mobile dans leur fiche s'ils écrivent)",
        r.mobiles_douteux || [], function (d) {
          return d.email + " : saisi « " + d.saisi + " » → " + (d.tel4 ? "4 derniers chiffres retenus " + d.tel4
            : "aucun chiffre utilisable, connexion impossible avant correction"); }),
      listeRapport("Doublons d'e-mail (réponse la plus récente gardée)", r.doublons, function (d) {
        return d.email + " : réponses " + d.ids_forms.join(", ") + ", gardée " + d.garde; }),
      listeRapport("Lignes inexploitables", r.inexploitables, function (d) {
        return "Id Forms " + d.forms_id + " : " + d.motif; }),
      listeRapport("Candidats déjà connus absents de ce fichier (non supprimés)", r.absents_du_fichier, function (e) { return e; })
    ]));
  }

  function importer(ev) {
    ev.preventDefault();
    var f = $("fa-import-fichier").files[0];
    if (!f) { toast("warning", ERREURS.fichier_manquant); return; }
    var fd = new FormData();
    fd.append("fichier", f);
    var bouton = ev.target.querySelector("button");
    bouton.disabled = true;
    api("POST", "/import", undefined, fd).then(function (d) {
      bouton.disabled = false;
      if (!d.ok) { toast("error", message(d)); return; }
      afficherRapport(d.rapport);
      toast("success", "Import terminé.");
      chargerCandidats();
    });
  }

  // --- Detail ------------------------------------------------------------------------------

  function dl(paires) {
    var d = el("dl", {"class": "fa-dl"});
    paires.forEach(function (p) {
      if (p[1] === null || p[1] === undefined || p[1] === "") return;
      d.appendChild(el("dt", {text: p[0]}));
      d.appendChild(el("dd", null, [p[1]]));
    });
    return d;
  }

  // Libelles de l'enonce : {id: texte} (questions, choix, messages, incidents, badges, fiches)
  function libelles(obj, acc) {
    acc = acc || {};
    if (Array.isArray(obj)) obj.forEach(function (x) { libelles(x, acc); });
    else if (obj && typeof obj === "object") {
      if (typeof obj.id === "string") {
        var t = obj.texte || obj.appelant || obj.txt || obj.name || (obj.num ? obj.col + " " + obj.num + " (jusqu'à " + obj.until + ")" : "");
        if (t) acc[obj.id] = t;
      }
      Object.keys(obj).forEach(function (k) { if (typeof obj[k] === "object") libelles(obj[k], acc); });
    }
    return acc;
  }

  function verdict(ep, a, corr, enonceLib) {
    var c = corr || {};
    if (ep === "appel" || ep === "situations") {
      var ch = c[a.choix];
      return ch && ch.points !== undefined ? ch.points + " pt" + (ch.points > 1 ? "s" : "") : "";
    }
    if (ep === "logique") {
      var q = c[a.question];
      if (!q || !q.a) return "";
      return a.choix === q.a ? el("span", {"class": "fa-ok", text: "juste"})
        : el("span", {"class": "fa-ko", text: "faux (attendu : " + (enonceLib[q.a] || q.a) + ")"});
    }
    if (ep === "mc") {
      var f = c[a.question];
      if (!f || !f.ans) return "";
      var bons = Object.keys(f.ans).filter(function (k) {
        return typeof a[k] === "string" && a[k].trim() === f.ans[k]; });
      return bons.length + "/4 (attendu : " + Object.keys(f.ans).map(function (k) { return f.ans[k]; }).join(", ") + ")";
    }
    if (ep === "acces") {
      var b = c[a.badge];
      if (!b || b.ok === undefined || a.type !== "decision") return "";
      return Number(a.decision) === Number(b.ok) ? el("span", {"class": "fa-ok", text: "juste"})
        : el("span", {"class": "fa-ko", text: "faux"});
    }
    return "";
  }

  var CHAMPS_CACHES = {aid: 1, t_ms: 1, recu_ms: 1, type: 1};

  function tableActions(ep, actions, corr, lib) {
    if (!actions || !actions.length) return el("p", {"class": "fa-muted", text: "Aucune action reçue."});
    var t = el("table", {"class": "fa-mini"}, [el("thead", null, [el("tr", null, [
      el("th", {text: "t (s)"}), el("th", {text: "reçu (s)"}), el("th", {text: "type"}),
      el("th", {text: "contenu"}), el("th", {text: "correction"})])])]);
    var tb = el("tbody");
    actions.forEach(function (a) {
      var contenu = Object.keys(a).filter(function (k) { return !CHAMPS_CACHES[k]; }).map(function (k) {
        var v = a[k];
        var s = typeof v === "object" ? JSON.stringify(v) : String(v);
        return k + " : " + (typeof v === "string" && lib[v] ? lib[v] + " [" + v + "]" : s);
      }).join(" · ");
      var sec = function (ms) { return typeof ms === "number" ? (ms / 1000).toFixed(1).replace(".", ",") : ""; };
      tb.appendChild(el("tr", null, [el("td", {text: sec(a.t_ms)}), el("td", {text: sec(a.recu_ms)}),
        el("td", {text: a.type || ""}), el("td", {text: contenu}), el("td", null, [verdict(ep, a, corr, lib)])]));
    });
    t.appendChild(tb);
    return t;
  }

  function listeEnonce(ep, enonce, corr) {
    if (!enonce) return el("p", {"class": "fa-muted", text: "Énoncé non tiré (épreuve pas commencée)."});
    var c = corr || {};
    var lib = libelles(enonce);
    var ol = el("ol");
    function choix(ch) {
      return el("ul", null, (ch || []).map(function (x) {
        var k = c[x.id] || {};
        return el("li", null, [x.texte, k.points !== undefined ? el("span", {"class": "fa-tag", text: k.points + " pt"}) : null,
          ep === "appel" ? el("span", {"class": "fa-muted", text: x.suite ? " → " + x.suite : " → fin de l'appel"}) : null]);
      }));
    }
    if (ep === "radio") {
      (enonce.messages || []).forEach(function (m) {
        var pm = c[m.id] ? c[m.id].pour_moi : m.pour_moi;  // reponse lue dans le corrige, plus dans l'enonce
        ol.appendChild(el("li", null, [m.texte, pm ? el("span", {"class": "fa-tag", text: "pour PC Org"}) : null,
          m.priorite ? el("span", {"class": "fa-tag", text: "PRIORITÉ"}) : null]));
      });
    } else if (ep === "appel") {
      (enonce.appels || []).forEach(function (ap) {
        ol.appendChild(el("li", null, [el("b", {text: ap.titre || ap.id}), el("ol", null, (ap.etapes || []).map(function (e) {
          return el("li", null, ["« " + e.appelant + " »", choix(e.choix)]);
        }))]));
      });
    } else if (ep === "logique" || ep === "situations") {
      (enonce.questions || []).forEach(function (q) {
        var att = (c[q.id] || {}).a;
        ol.appendChild(el("li", null, [q.texte, choix(q.choix),
          att ? el("div", {"class": "fa-muted", text: "Attendu : " + (lib[att] || att)}) : null]));
      });
    } else if (ep === "mc") {
      (enonce.fiches || []).forEach(function (f) {
        var ans = (c[f.id] || {}).ans;
        ol.appendChild(el("li", null, [f.texte, ans ? el("div", {"class": "fa-muted",
          text: "Attendu : " + Object.keys(ans).map(function (k) { return k + " " + ans[k]; }).join(", ")}) : null]));
      });
    } else if (ep === "patrouilles") {
      (enonce.INCIDENTS || []).forEach(function (i) {
        ol.appendChild(el("li", null, [i.txt + " (" + i.type + ", " + i.zone + ", à " + i.t + " s, échéance " + i.dl + " s)"]));
      });
    } else if (ep === "acces") {
      ol.appendChild(el("p", {"class": "fa-muted", text: "Heure " + enonce.heure + ", couleurs admises : " + (enonce.couleurs || []).join(", ")}));
      (enonce.badges || []).forEach(function (b) {
        ol.appendChild(el("li", null, [b.col + " " + b.num + " jusqu'à " + b.until,
          el("span", {"class": "fa-tag", text: (c[b.id] ? c[b.id].ok : b.ok) ? "à laisser entrer" : "à refuser"})]));
      });
    }
    return ol;
  }

  function blocEpreuve(e, ep, corr) {
    ep = ep || {};
    var lib = libelles(ep.enonce);
    var score = typeof ep.score === "number" ? ep.score + " / 100" : "";
    var duree = ep.debut && ep.fin ? fmtDuree((new Date(ep.fin) - new Date(ep.debut)) / 1000) : "";
    var d = el("details", {"class": "fa-ep"}, [
      el("summary", null, [icone("chevron_right"), NOMS[e], el("span", {"class": "fa-tag", text: ETATS_EP[ep.etat] || ep.etat || ""}),
        (ep.drapeaux || []).length ? el("span", null, ep.drapeaux.map(function (f) { return el("span", {"class": "fa-flag", text: f}); })) : null,
        el("span", {"class": "fa-score", text: score})]),
      el("div", {"class": "fa-ep-b"}, [
        dl([["Début", fmtDate(ep.debut)], ["Fin", fmtDate(ep.fin)], ["Durée réelle", duree]]),
        el("h4", {text: "Énoncé tiré"}), listeEnonce(e, ep.enonce, corr),
        el("h4", {text: "Actions et réponses reçues (" + (ep.actions || []).length + ")"}), tableActions(e, ep.actions, corr, lib),
        ep.detail && Object.keys(ep.detail).length ? el("h4", {text: "Détail du score"}) : null,
        ep.detail && Object.keys(ep.detail).length ? el("pre", {"class": "fa-pre", text: JSON.stringify(ep.detail, null, 2)}) : null
      ])]);
    return d;
  }

  function blocTentative(t, corr, titre) {
    var traces = (t.reprises_trace || []).map(function (r) {
      return fmtDate(r.date) + " après abandon de « " + (NOMS[r.epreuve] || r.epreuve) + " » (IP " + (r.ip || "?") + ")";
    }).join(" ; ");
    var reinit = t.reinitialisation ? fmtDate(t.reinitialisation.date) + " par " + t.reinitialisation.auteur +
      " : " + t.reinitialisation.motif : "";
    var box = el("div", null, [
      el("h3", {text: titre}),
      dl([["Statut", pill(t.statut)], ["Début", fmtDate(t.debut)], ["Fin", fmtDate(t.fin)],
          ["Coefficient", t.coef && t.coef !== 1 ? "x " + fmtNum(t.coef) + " (aménagement)" : "1 (aucun aménagement)"],
          ["Reprises", String(t.reprises || 0) + (traces ? " : " + traces : "")],
          ["Score global", t.global === null || t.global === undefined ? "" : fmtNum(t.global) + " / 100"],
          ["Réinitialisation", reinit]])
    ]);
    EPREUVES.forEach(function (e) { box.appendChild(blocEpreuve(e, (t.epreuves || {})[e], corr[e])); });
    return box;
  }

  function ouvrirDetail(id) {
    ouvert = id;
    corpsTableau();
    var corps = vider($("fa-d-corps"));
    corps.appendChild(el("p", {"class": "fa-muted", text: "Chargement..."}));
    $("fa-detail").hidden = false;
    api("GET", "/tentative/" + encodeURIComponent(id)).then(function (d) {
      if (ouvert !== id) return;
      vider(corps);
      if (!d.ok) { corps.appendChild(el("p", {text: message(d)})); return; }
      var c = d.candidat, t = d.tentative;
      $("fa-d-titre").textContent = (c.prenom || "") + " " + (c.nom || "");
      corps.appendChild(dl([["E-mail", c.email], ["Id Forms", c.forms_id === null ? "" : String(c.forms_id)],
        ["Réponse Forms", fmtDate(c.forms_repondu_le)], ["Vœux de créneau", texteVoeux(c, true) || "aucun"],
        ["Fictif", c.fictif ? "oui" : ""]]));

      // Identification (blocage anti-bruteforce)
      var bl = d.blocage || {echecs_15min: 0, echecs_24h: 0, bloque: false};
      var ligneId = el("div", {"class": "fa-actions-d"}, [
        el("span", {"class": bl.bloque ? "fa-ko" : "fa-muted", text: "Identification : " + (bl.bloque
          ? "Bloqué (" + bl.echecs_15min + " échecs en 15 min, " + bl.echecs_24h + " sur 24 h)"
          : "Non bloqué")})]);
      if (bl.echecs_24h > 0) {
        var bDeb = el("button", {"class": "fa-btn", onclick: function () {
          bDeb.disabled = true;
          api("POST", "/candidat/" + encodeURIComponent(id) + "/debloquer", {}).then(function (r) {
            if (!r.ok) { bDeb.disabled = false; toast("error", message(r)); return; }
            toast("success", "Candidat débloqué.");
            ouvrirDetail(id);
          });
        }}, [icone("lock_open"), "Débloquer"]);
        ligneId.appendChild(bDeb);
      }
      corps.appendChild(ligneId);

      // Mobile : saisie du questionnaire, correction a la main (erreur de frappe du candidat)
      var ligneMob = el("div", {"class": "fa-actions-d"}, [
        el("span", {"class": c.mobile_douteux ? "fa-ko" : "fa-muted", text: "Mobile : " + (c.tel || "illisible") +
          (c.tel_saisi && c.tel_saisi !== c.tel ? " (saisi : « " + c.tel_saisi + " »)" : "") +
          (c.mobile_corrige ? " · corrigé à la main" : "")})]);
      var champMob = el("input", {type: "tel", id: "fa-d-mobile", placeholder: "06 12 34 56 78", "class": "fa-input-court"});
      champMob.setAttribute("aria-label", "Nouveau numéro de mobile");
      var bMob = el("button", {"class": "fa-btn", onclick: function () {
        bMob.disabled = true;
        api("POST", "/candidat/" + encodeURIComponent(id) + "/mobile", {tel: champMob.value}).then(function (r) {
          bMob.disabled = false;
          if (!r.ok) { toast("error", r.error === "mobile_invalide" ? "Numéro invalide : 10 chiffres, commençant par 0." : message(r)); return; }
          toast("success", "Mobile corrigé : le candidat peut s'identifier avec " + r.tel.slice(-4) + ".");
          ouvrirDetail(id);
        });
      }}, [icone("edit"), "Corriger le mobile"]);
      ligneMob.appendChild(champMob);
      ligneMob.appendChild(bMob);
      corps.appendChild(ligneMob);

      // Amenagement
      var chk = el("input", {type: "checkbox", id: "fa-d-amen"});
      chk.checked = !!c.amenagement;
      var note = el("div", {"class": "fa-note", text: t
        ? "Tentative déjà commencée : le coefficient a été figé au clic « Commencer » (x " + fmtNum(t.coef) + "). Changer l'aménagement n'a plus d'effet sur elle, seulement sur une nouvelle tentative après réinitialisation."
        : "Le coefficient (réglages) sera figé au clic « Commencer » du candidat ; il allonge tous les délais du test."});
      chk.addEventListener("change", function () {
        chk.disabled = true;
        api("POST", "/candidat/" + encodeURIComponent(id) + "/amenagement", {actif: chk.checked}).then(function (r) {
          chk.disabled = false;
          if (!r.ok) { chk.checked = !chk.checked; toast("error", message(r)); return; }
          toast(r.tentative_commencee ? "warning" : "success", r.tentative_commencee
            ? "Aménagement enregistré, sans effet sur la tentative déjà commencée."
            : "Aménagement " + (r.amenagement ? "activé." : "retiré."));
          chargerCandidats();
        });
      });
      corps.appendChild(el("label", {"class": "fa-switch"}, [chk, "Temps aménagé"]));
      corps.appendChild(note);

      // Validation d'office (dispense du test)
      var chkD = el("input", {type: "checkbox", id: "fa-d-disp"});
      chkD.checked = !!c.dispense;
      chkD.addEventListener("change", function () {
        chkD.disabled = true;
        api("POST", "/candidat/" + encodeURIComponent(id) + "/dispense", {actif: chkD.checked}).then(function (r) {
          chkD.disabled = false;
          if (!r.ok) { chkD.checked = !chkD.checked; toast("error", message(r)); return; }
          toast("success", r.dispense ? "Validé d'office : direct en formation, exclu de la campagne."
            : "Validation d'office retirée.");
          chargerCandidats();
          ouvrirDetail(id);
        });
      });
      corps.appendChild(el("label", {"class": "fa-switch"}, [chkD, "Validé d'office (dispense du test, direct en formation)"]));

      corps.appendChild(blocDecision(id, c, d.creneaux || [], d.global));
      var blocLP = blocLaissezPasser(c);
      if (blocLP) corps.appendChild(blocLP);

      // Reinitialisation
      if (t) {
        corps.appendChild(el("div", {"class": "fa-actions-d"}, [
          el("button", {"class": "fa-btn fa-danger", onclick: function () { reinitialiser(id, c); }},
             [icone("restart_alt"), "Réinitialiser la tentative"])]));
        corps.appendChild(blocTentative(t, d.corrige || {}, "Tentative en cours de validité"));
      } else {
        corps.appendChild(el("p", {"class": "fa-muted", text: "Aucune tentative : le candidat n'a pas commencé."}));
      }
      (d.historique || []).slice().reverse().forEach(function (h, i) {
        var det = el("details", {"class": "fa-ep"}, [el("summary", null, [icone("history"),
          "Tentative réinitialisée " + (i + 1) + " (" + fmtDate(h.debut) + ")"]), el("div", {"class": "fa-ep-b"}, [blocTentative(h, d.corrige || {}, "")])]);
        corps.appendChild(det);
      });
      if ((d.envois || []).length) {
        corps.appendChild(el("h3", {text: "E-mails"}));
        corps.appendChild(el("ul", null, d.envois.map(function (e) {
          return el("li", {text: e.type + " : " + e.statut + " " + fmtDate(e.envoye_le || e.cree_le) + (e.erreur ? " (" + e.erreur + ")" : "")});
        })));
      }
      if ((d.journal || []).length) {
        corps.appendChild(el("h3", {text: "Journal d'administration"}));
        corps.appendChild(el("ul", null, d.journal.map(function (j) {
          var det = j.details || {};
          var txt = j.action === "amenagement" ? "aménagement " + (det.apres ? "activé" : "retiré")
            : j.action === "reinitialisation" ? "réinitialisation : " + det.motif
            : j.action === "deblocage" ? "déblocage de l'identification (" + det.supprimes + " échecs supprimés)"
            : j.action === "dispense" ? (det.apres ? "validé d'office" : "validation d'office retirée")
            : j.action === "decision" ? "décision : " + ((det.apres || {}).decision ? DECISIONS[det.apres.decision] : "aucune") +
              ((det.apres || {}).creneau ? " (" + (((d.creneaux || []).filter(function (x) { return x.id === det.apres.creneau; })[0] || {}).libelle || "créneau " + det.apres.creneau) + ")" : "")
            : j.action === "mobile_corrige" ? "mobile corrigé (" + det.tel4 + ")"
            : j.action === "envoi_annule" ? "e-mail « " + (TYPES_EMAIL[det.type] || det.type) + " » retiré de la file (décision changée)"
            : j.action;
          return el("li", {text: fmtDate(j.t) + " - " + j.auteur + " - " + txt});
        })));
      }
    });
  }

  // Decision du DOA dans la fiche : liste initiale (avec creneau), complementaire, non retenu
  function blocDecision(id, c, creneaux, global) {
    var box = el("div", {"class": "fa-bloc-d"}, [el("h3", {text: "Décision après le test" +
      (global === null || global === undefined ? "" : " (score global " + fmtNum(global) + " / 100)")})]);
    if (c.dispense) {
      box.appendChild(el("p", {"class": "fa-muted", text: "Validé d'office : direct en formation, pas de décision ni d'e-mail de la campagne."}));
      return box;
    }
    var boutons = [];
    function envoyer(decision, creneau) {
      boutons.forEach(function (b) { b.disabled = true; });
      api("POST", "/candidat/" + encodeURIComponent(id) + "/decision", {decision: decision, creneau: creneau}).then(function (r) {
        if (!r.ok) { boutons.forEach(function (b) { b.disabled = false; }); toast("error", message(r)); return; }
        toast(r.depassement ? "warning" : "success", r.depassement
          ? "Décision enregistrée. Attention : ce créneau dépasse son nombre de places" + (r.decision === "complementaire" ? " de réserve." : ".")
          : "Décision enregistrée : " + (r.decision ? DECISIONS[r.decision] : "aucune") + ".");
        chargerCandidats();
        ouvrirDetail(id);
      });
    }
    var choix = el("div", {"class": "fa-choix", role: "group", "aria-label": "Décision"});
    [[null, "Aucune"], ["convoque", DECISIONS.convoque], ["complementaire", DECISIONS.complementaire],
     ["non_retenu", DECISIONS.non_retenu]].forEach(function (o) {
      var actif = (c.decision || null) === o[0];
      var b = el("button", {type: "button", "class": actif ? "is-on" : null, "aria-pressed": actif ? "true" : "false",
        text: o[1], onclick: function () {
          if (!actif) envoyer(o[0], o[0] === "convoque" || o[0] === "complementaire" ? (c.creneau || null) : null);
        }});
      boutons.push(b);
      choix.appendChild(b);
    });
    box.appendChild(choix);
    if (c.decision === "convoque" || c.decision === "complementaire") {
      // Liste initiale : creneau sur les places ; liste complementaire : creneau de reserve
      // (a appeler en cas de desistement sur ce creneau), compte sur la reserve.
      var reserve = c.decision === "complementaire";
      var titreSel = reserve ? "Créneau de réserve" : "Créneau de sélection";
      var occupe = function (cr) { return reserve ? cr.reserve_attribuee : cr.attribues; };
      var limite = function (cr) { return reserve ? cr.reserve : cr.places; };
      var sel = el("select", {"aria-label": titreSel},
        [el("option", {value: "", text: reserve ? "Aucun créneau de réserve" : "Choisir un créneau..."})]);
      creneaux.forEach(function (cr) {
        var plein = occupe(cr) >= limite(cr) && cr.id !== c.creneau;
        var v = cr.voeu_effectif;
        var rang = v && v === c.voeu1 ? " · 1er vœu" : v && v === c.voeu2 ? " · 2e vœu" : "";
        sel.appendChild(el("option", {value: cr.id, text: cr.libelle + " (" + occupe(cr) + " / " + limite(cr) +
          (reserve ? " en réserve" : "") + ")" + rang + (plein ? " · complet" : "")}));
      });
      sel.value = c.creneau || "";
      sel.addEventListener("change", function () { sel.disabled = true; envoyer(c.decision, sel.value || null); });
      boutons.push(sel);
      box.appendChild(el("label", {"class": "fa-field"}, [titreSel, sel]));
      var cur = creneaux.filter(function (cr) { return cr.id === c.creneau; })[0];
      if (c.creneau && c.creneau_force) {
        box.appendChild(el("p", {"class": "fa-plein", text: "Créneau hors vœux : donné d'office par la répartition automatique (vœux : " +
          (texteVoeux(c, false) || "aucun") + "). Prévenez le candidat ; choisir un autre créneau retire cette marque."}));
      }
      if (!creneaux.length) {
        box.appendChild(el("p", {"class": "fa-plein", text: "Aucun créneau : créez-les dans l'onglet Réglages."}));
      } else if (!c.creneau && !reserve) {
        box.appendChild(el("p", {"class": "fa-plein", text: "Sans créneau, la convocation ne partira pas."}));
      } else if (cur && occupe(cur) > limite(cur)) {
        box.appendChild(el("p", {"class": "fa-plein", text: (reserve ? "Réserve" : "Créneau") + " au-delà de ses places : " +
          occupe(cur) + " / " + limite(cur) + "."}));
      }
    }
    if (c.decision_le) box.appendChild(el("p", {"class": "fa-muted", text: "Décidé le " + fmtDate(c.decision_le) + "."}));
    return box;
  }

  // Laissez-passer Asker dans la fiche : etat, lien /v copiable, mise a jour, desistement
  function blocLaissezPasser(c) {
    var a = c.asker || null;
    if (!a && !c.asker_retire && !c.desistement && c.decision !== "convoque") return null;
    var box = el("div", {"class": "fa-bloc-d"}, [el("h3", null, ["Laissez-passer Asker ", pastilleLP(c.laissez_passer)])]);
    if (a && a.reference_visite) {
      var paires = [["État Asker", (ETATS_ASKER[a.etat] || a.etat || "inconnu") +
        (a.statut_visite === "a_valider" ? " · visite à valider dans Asker (QR inutilisable en attendant)" : "")],
        ["Mis à jour", fmtDate(a.maj)]];
      box.appendChild(dl(paires));
      if (a.lien) {
        var copier = el("button", {"class": "fa-btn", type: "button", onclick: function () {
          if (!navigator.clipboard) { toast("warning", "Copie impossible : sélectionnez le lien à la main."); return; }
          navigator.clipboard.writeText(a.lien).then(function () { toast("success", "Lien du laissez-passer copié."); },
            function () { toast("warning", "Copie impossible : sélectionnez le lien à la main."); });
        }}, [icone("content_copy"), "Copier le lien"]);
        // lien deja controle par le serveur (laissez_passer.lien_sur) ; jamais un autre schema que http(s)
        var lienSur = /^https?:\/\//i.test(a.lien || "");
        box.appendChild(el("div", {"class": "fa-actions-d"}, [lienSur
          ? el("a", {"class": "fa-lien-lp", href: a.lien, target: "_blank", rel: "noopener noreferrer", text: a.lien})
          : el("span", {"class": "fa-muted", text: "Lien invalide reçu d'Asker"}), copier]));
      }
    } else if (c.asker_retire) {
      box.appendChild(el("p", {"class": "fa-muted", text: "Retiré de la visite Asker le " + fmtDate(c.asker_retire.le) + "."}));
    } else {
      box.appendChild(el("p", {"class": "fa-muted", text: "Pas encore de laissez-passer : synchronisez son créneau (bloc « Laissez-passer Asker » de l'onglet Candidats)."}));
    }
    if (c.desistement) {
      box.appendChild(el("p", {"class": "fa-plein", text: "Désisté le " + fmtDate(c.desistement.le) + "."}));
    }
    return box;
  }

  // --- Laissez-passer Asker (onglet Candidats) ------------------------------------------------

  var askerEtat = null;

  function chargerAsker() {
    return api("GET", "/asker/etat").then(function (d) {
      if (!d.ok) return;
      askerEtat = d;
      afficherAlertesAsker(d.alertes || []);
      $("fa-asker").hidden = !d.configure;
      if (d.configure) afficherResumeAsker(d.creneaux || []);
    });
  }

  function afficherAlertesAsker(alertes) {
    var z = vider($("fa-asker-alertes"));
    alertes.forEach(function (a) {
      var b = el("button", {"class": "fa-btn", type: "button", onclick: function () {
        b.disabled = true;
        api("POST", "/asker/alerte/" + encodeURIComponent(a.id) + "/traiter", {}).then(function (r) {
          if (!r.ok) { b.disabled = false; toast("error", message(r)); return; }
          toast("success", "Alerte marquée traitée.");
          chargerAsker();
        });
      }}, [icone("done"), "Traité"]);
      z.appendChild(el("div", {"class": "fa-alerte-lp", role: "status"}, [icone("person_remove"),
        el("span", {"class": "fa-alerte-t", text: fmtDate(a.cree_le) + " : " + a.texte}), b]));
    });
  }

  function afficherResumeAsker(creneaux) {
    var sel = $("fa-asker-creneau"), garde = sel.value;
    vider(sel);
    creneaux.forEach(function (c) { sel.appendChild(el("option", {value: c.id, text: c.libelle + (c.complet ? "" : " (incomplet)")})); });
    if (garde) sel.value = garde;
    $("fa-asker-sync-un").disabled = !creneaux.length;
    var z = vider($("fa-asker-resume"));
    if (!creneaux.length) {
      z.appendChild(el("p", {"class": "fa-muted", text: "Aucun créneau : créez-les dans l'onglet Réglages."}));
      return;
    }
    var tb = el("tbody");
    creneaux.forEach(function (c) {
      var horaires = c.du ? c.du.split("-").reverse().join("/") + (c.de ? " " + c.de : "") + (c.a ? "-" + c.a : "") : "";
      var visite = c.synchronise_le ? (c.statut_visite === "a_valider" ? "à valider dans Asker" : (c.statut_visite || "synchronisée")) +
        " (" + fmtDate(c.synchronise_le) + ")" : "jamais synchronisée";
      tb.appendChild(el("tr", null, [el("td", {text: c.libelle}), el("td", {text: horaires}),
        el("td", {"class": c.complet ? null : "fa-plein", text: c.complet ? "complet" : "manque : " + c.manques.join(", ")}),
        el("td", {"class": "fa-num", text: String(c.convoques)}),
        el("td", {"class": "fa-num" + (c.laissez_passer < c.convoques ? " fa-plein" : ""), text: String(c.laissez_passer)}),
        el("td", {"class": "fa-num", text: String(c.confirmes)}), el("td", {"class": "fa-num", text: String(c.arrives)}),
        el("td", {"class": "fa-num" + (c.desistes ? " fa-plein" : ""), text: String(c.desistes)}),
        el("td", {"class": c.statut_visite === "a_valider" || c.a_valider ? "fa-plein" : null, text: visite})]));
    });
    z.appendChild(el("div", {"class": "fa-table-wrap fa-rep-wrap"}, [el("table", {"class": "fa-table fa-rep-table"}, [
      el("thead", null, [el("tr", null, [el("th", {text: "Créneau"}), el("th", {text: "Horaires"}), el("th", {text: "Réglages"}),
        el("th", {"class": "fa-num", text: "Convoqués"}), el("th", {"class": "fa-num", text: "Laissez-passer"}),
        el("th", {"class": "fa-num", text: "Confirmés"}), el("th", {"class": "fa-num", text: "Arrivés"}),
        el("th", {"class": "fa-num", text: "Désistés"}), el("th", {text: "Visite Asker"})])]), tb])]));
  }

  function afficherRapportAsker(creneaux) {
    var z = vider($("fa-asker-rapport"));
    var lignes = creneaux.map(function (c) {
      var t;
      if (c.statut === "incomplet") t = "non envoyé, réglages incomplets (" + c.manques.join(", ") + ")";
      else if (c.statut === "erreur") t = "erreur : " + (c.erreur ? c.erreur.message : "inconnue");
      else t = pluriel(c.synchronises, "visiteur") + " synchronisé(s) dont " + c.nouveaux + " nouveau(x), " +
        pluriel(c.retires, "retrait") + (c.a_valider ? " ; visite à valider dans Asker (QR inutilisable en attendant)" : "") +
        (c.absents_reponse ? " ; " + c.absents_reponse + " absent(s) de la réponse d'Asker" : "");
      return el("li", {"class": c.statut === "synchronise" && !c.a_valider ? null : "fa-plein", text: c.libelle + " : " + t});
    });
    z.appendChild(el("div", {"class": "fa-rapport"}, [el("b", {text: "Rapport de synchronisation"}), el("ul", null, lignes)]));
  }

  function synchroniserAsker(creneauId) {
    var lib = creneauId ? ($("fa-asker-creneau").selectedOptions[0] || {}).textContent : null;
    var contenu = el("div", null, [
      el("p", {text: creneauId ? "Créneau « " + lib + " » : envoi de ses convoqués à Asker." :
        "Tous les créneaux complets : envoi de leurs convoqués à Asker (un créneau sans convoqué est envoyé vide)."}),
      el("p", {"class": "fa-muted", text: "Asker crée les laissez-passer à votre nom, sans e-mail ni SMS, et retire de la visite les candidats qui ne sont plus convoqués sur ce créneau. Un laissez-passer existant garde son lien et son QR."})]);
    modale("Synchroniser les laissez-passer", contenu, "Synchroniser").then(function (ok) {
      if (!ok) return;
      var boutons = [$("fa-asker-sync"), $("fa-asker-sync-un")];
      boutons.forEach(function (b) { b.disabled = true; });
      api("POST", "/asker/synchroniser", creneauId ? {creneau_id: creneauId} : {}).then(function (r) {
        boutons.forEach(function (b) { b.disabled = false; });
        if (!r.ok) { toast("error", message(r)); return; }
        afficherRapportAsker(r.creneaux || []);
        var erreurs = (r.creneaux || []).filter(function (c) { return c.statut === "erreur"; }).length;
        toast(erreurs ? "warning" : "success", erreurs ? pluriel(erreurs, "créneau") + " en erreur : voir le rapport." : "Laissez-passer synchronisés.");
        chargerAsker();
        chargerCandidats();
      });
    });
  }

  function actualiserAsker() {
    var b = $("fa-asker-actualiser");
    b.disabled = true;
    api("POST", "/asker/actualiser", {}).then(function (r) {
      b.disabled = false;
      if (!r.ok) { toast("error", message(r)); return; }
      toast(r.desistements ? "warning" : "success", r.desistements ? pluriel(r.desistements, "désistement") + " : voir les alertes en tête de l'onglet."
        : pluriel(r.maj, "laissez-passer") + " mis à jour.");
      chargerAsker();
      chargerCandidats();
    });
  }

  // --- Candidat ajoute a la main -------------------------------------------------------------

  function ajouterCandidat(e) {
    e.preventDefault();
    var corps = {prenom: $("fa-ac-prenom").value, nom: $("fa-ac-nom").value, email: $("fa-ac-email").value.trim(),
                 tel: $("fa-ac-tel").value};
    var b = $("fa-ac-go");
    b.disabled = true;
    api("POST", "/candidats/ajouter", corps).then(function (r) {
      b.disabled = false;
      if (!r.ok) { toast("error", message(r)); return; }
      toast("success", "Candidat ajouté : " + r.email + " + " + r.tel4 + ".");
      ["fa-ac-prenom", "fa-ac-nom", "fa-ac-email", "fa-ac-tel"].forEach(function (i) { $(i).value = ""; });
      chargerCandidats();
    });
  }

  // --- Comptes test --------------------------------------------------------------------------

  var TYPES_EMAIL = {invitation: "Invitation", convocation: "Convocation", complementaire: "Liste complémentaire", refus: "Refus"};
  var TYPE_DE_DECISION = {convoque: "convocation", complementaire: "complementaire", non_retenu: "refus"};

  function chargerComptesTest() {
    api("GET", "/comptes-test").then(function (d) {
      var z = vider($("fa-ct-liste"));
      $("fa-ct-asker").hidden = !(d.ok && d.asker && d.comptes.length);
      if (!d.ok) { z.appendChild(el("p", {"class": "fa-muted", text: message(d)})); return; }
      if (!d.comptes.length) { z.appendChild(el("p", {"class": "fa-muted", text: "Aucun compte test."})); return; }
      z.appendChild(el("div", {"class": "fa-table-wrap fa-ct-wrap"}, [el("table", {"class": "fa-ct-table"}, [
        el("thead", null, [el("tr", null, ["Nom", "Identifiant", "Test", "Parcours", "Créneau", "Laissez-passer", "E-mail réel", ""].map(function (t) {
          return el("th", {text: t}); }))]),
        el("tbody", null, d.comptes.map(function (c) { return ligneCompteTest(c, d); }))])]));
    });
  }

  function ligneCompteTest(c, d) {
    var selD = el("select", {"aria-label": "Parcours du compte test"});
    [["", "Aucun"], ["convoque", DECISIONS.convoque], ["complementaire", DECISIONS.complementaire],
     ["non_retenu", DECISIONS.non_retenu]].forEach(function (x) { selD.appendChild(el("option", {value: x[0], text: x[1]})); });
    selD.value = c.decision || "";
    var selC = el("select", {"aria-label": "Créneau du compte test"});
    selC.appendChild(el("option", {value: "", text: "Aucun"}));
    d.creneaux.forEach(function (x) { selC.appendChild(el("option", {value: x.id, text: x.libelle})); });
    selC.value = c.creneau || "";
    function majCreneau() { selC.disabled = ["convoque", "complementaire"].indexOf(selD.value) < 0; }
    majCreneau();
    function enregistrer() {
      majCreneau();
      api("POST", "/compte-test/" + encodeURIComponent(c.id) + "/parcours",
          {decision: selD.value || null, creneau: selC.disabled ? null : (selC.value || null)}).then(function (r) {
        if (!r.ok) { toast("error", message(r)); return; }
        toast("success", "Parcours du compte test enregistré" + (r.decision === "convoque" && r.creneau && d.asker
          ? " : synchronisez les comptes test avec Asker pour son laissez-passer." : "."));
        chargerComptesTest();
      });
    }
    selD.addEventListener("change", enregistrer);
    selC.addEventListener("change", enregistrer);
    var lp = c.laissez_passer ? [el("span", {"class": "fa-lp fa-lp-" + c.laissez_passer, text: LP[c.laissez_passer] || c.laissez_passer})] : [el("span", {"class": "fa-muted", text: "aucun"})];
    if (c.lien) lp.push(" ", el("a", {href: c.lien, target: "_blank", rel: "noopener", text: "ouvrir"}));
    var selE = el("select", {"aria-label": "Type d'e-mail à envoyer"});
    Object.keys(TYPES_EMAIL).forEach(function (k) {
      var deja = c.emails_test && c.emails_test[k];
      selE.appendChild(el("option", {value: k, text: TYPES_EMAIL[k] + (deja ? " (envoyé " + fmtDate(deja) + ")" : "")}));
    });
    selE.value = TYPE_DE_DECISION[c.decision] || "invitation";
    var envoyer = el("button", {"class": "fa-btn fa-btn-sm", type: "button", title: "Envoyer maintenant l'e-mail réel à " + c.email,
      onclick: function () {
        envoyer.disabled = true;
        api("POST", "/compte-test/" + encodeURIComponent(c.id) + "/email", {type: selE.value}).then(function (r) {
          envoyer.disabled = false;
          if (!r.ok) { toast("error", message(r)); return; }
          toast("success", TYPES_EMAIL[selE.value] + " envoyée à " + c.email + ".");
          chargerComptesTest();
        });
      }}, [icone("send"), "Envoyer"]);
    return el("tr", null, [
      el("td", null, [el("b", {text: (c.prenom + " " + c.nom).trim()}), el("div", {"class": "fa-muted", text: c.email})]),
      el("td", {text: c.tel4 ? "e-mail + " + c.tel4 : ""}),
      el("td", null, [pill(c.statut)]),
      el("td", null, [selD]), el("td", null, [selC]),
      el("td", null, lp),
      el("td", null, [el("div", {"class": "fa-inline fa-ct-mail"}, [selE, envoyer])]),
      el("td", null, [el("button", {"class": "fa-icon-btn", type: "button", title: "Supprimer ce compte test", "aria-label": "Supprimer ce compte test",
        onclick: function () { supprimerCompteTest(c); }}, [icone("delete")])])]);
  }

  function synchroniserComptesTest() {
    var b = $("fa-ct-asker");
    b.disabled = true;
    api("POST", "/asker/synchroniser", {seulement_tests: true}).then(function (r) {
      b.disabled = false;
      if (!r.ok) { toast("error", message(r)); return; }
      var tests = (r.creneaux || []).map(function (x) { return x.test; }).filter(Boolean);
      var erreurs = tests.filter(function (x) { return x.statut === "erreur" || x.statut === "incomplet"; });
      if (!tests.length) toast("warning", "Aucun compte test en liste initiale sur un créneau.");
      else if (erreurs.length) toast("error", erreurs.map(function (x) {
        return x.libelle + " : " + (x.erreur ? x.erreur.message : "créneau incomplet (" + x.manques.join(", ") + ")"); }).join(" ; "));
      else toast("success", "Visites TEST synchronisées : " + pluriel(tests.reduce(function (n, x) { return n + x.synchronises; }, 0), "laissez-passer") + ".");
      chargerComptesTest();
    });
  }

  function ajouterCompteTest(e) {
    e.preventDefault();
    var corps = {prenom: $("fa-ct-prenom").value, nom: $("fa-ct-nom").value, email: $("fa-ct-email").value.trim(),
                 tel: $("fa-ct-tel").value, amenagement: $("fa-ct-amen").checked};
    var b = $("fa-ct-go");
    b.disabled = true;
    api("POST", "/comptes-test", corps).then(function (r) {
      b.disabled = false;
      if (!r.ok) { toast("error", message(r)); return; }
      toast("success", (r.cree ? "Compte test ajouté" : "Compte test mis à jour") + " : " + r.email + " + " + r.tel4 + ".");
      ["fa-ct-prenom", "fa-ct-nom", "fa-ct-email", "fa-ct-tel"].forEach(function (i) { $(i).value = ""; });
      $("fa-ct-amen").checked = false;
      chargerComptesTest();
      if ($("fa-f-fictifs").checked) chargerCandidats();
    });
  }

  function supprimerCompteTest(c) {
    modale("Supprimer le compte test",
      el("p", {text: "Supprimer " + c.email + " avec ses tentatives et ses envois ? Cette suppression est définitive."}),
      "Supprimer", "fa-danger").then(function (ok) {
      if (!ok) return;
      api("POST", "/compte-test/" + encodeURIComponent(c.id) + "/supprimer", {}).then(function (r) {
        if (!r.ok) { toast("error", message(r)); return; }
        toast("success", "Compte test supprimé.");
        chargerComptesTest();
        if ($("fa-f-fictifs").checked) chargerCandidats();
      });
    });
  }

  // --- Validation d'office en lot, decision par score ----------------------------------------

  function validerDOffice() {
    var texte = $("fa-disp-emails").value;
    if (!texte.trim()) { toast("warning", ERREURS.emails_vides); return; }
    var b = $("fa-disp-go");
    b.disabled = true;
    api("POST", "/candidats/dispense", {emails: texte}).then(function (r) {
      b.disabled = false;
      if (!r.ok) { toast("error", message(r)); return; }
      var z = vider($("fa-disp-res"));
      z.appendChild(el("div", {"class": "fa-rapport"}, [
        el("div", {"class": "fa-kpis"}, [kpi(r.valides.length, "validés d'office"), kpi(r.deja.length, "déjà validés"),
          kpi(r.inconnus.length, "inconnus de la base", r.inconnus.length > 0)]),
        listeRapport("Validés d'office", r.valides, function (e) { return e; }),
        listeRapport("Déjà validés", r.deja, function (e) { return e; }),
        listeRapport("Adresses inconnues de la base (ou candidats fictifs)", r.inconnus, function (e) { return e; })]));
      if (r.valides.length) $("fa-disp-emails").value = "";
      toast("success", pluriel(r.valides.length, "candidat") + " validé(s) d'office.");
      chargerCandidats();
    });
  }

  // --- Repechage : non retenus -> liste complementaire ------------------------------------------

  var apercuRepechage = null;

  function paramsRepechage() {
    var mode = document.querySelector('input[name="fa-rp-mode"]:checked').value;
    return mode === "emails" ? {emails: $("fa-rp-emails").value} : {n: Number($("fa-rp-n").value)};
  }

  function invaliderRepechage() {
    apercuRepechage = null;
    $("fa-rp-appliquer").disabled = true;
    $("fa-rp-emails-l").hidden = document.querySelector('input[name="fa-rp-mode"]:checked').value !== "emails";
  }

  function afficherRepechage(r) {
    var z = vider($("fa-rp-res"));
    var refus = r.candidats.filter(function (c) { return c.refus_envoye; }).length;
    z.appendChild(el("div", {"class": "fa-kpis"}, [
      kpi(r.appliquer ? r.modifies : r.candidats.length, r.appliquer ? "passés en liste complémentaire" : "à passer en liste complémentaire"),
      kpi(refus, "refus déjà envoyé", refus > 0), kpi(r.restants, "non retenus restants")]));
    if (r.candidats.length) {
      z.appendChild(el("div", {"class": "fa-table-wrap fa-rep-wrap"}, [el("table", {"class": "fa-table fa-rep-table"}, [
        el("thead", null, [el("tr", null, ["Nom", "Prénom", "E-mail", "Score final", ""].map(function (t) { return el("th", {text: t}); }))]),
        el("tbody", null, r.candidats.map(function (c) {
          return el("tr", null, [el("td", {text: c.nom}), el("td", {text: c.prenom}), el("td", {text: c.email}),
            el("td", {"class": "fa-num", text: fmtNum(c.final)}),
            el("td", null, [c.refus_envoye ? el("span", {"class": "fa-plein", text: "refus déjà envoyé"}) : null])]);
        }))])]));
    }
    var autres = listeRapport("Pas en « non retenu » (ignorés)", r.autres, function (x) {
      return x.email + " : " + (x.decision ? (DECISIONS[x.decision] || x.decision) : "sans décision"); });
    var inc = listeRapport("Adresses inconnues de la base", r.inconnus, function (e) { return e; });
    if (autres || inc) z.appendChild(el("div", {"class": "fa-rapport"}, [autres, inc]));
    z.appendChild(el("p", {"class": "fa-muted", text: r.appliquer
      ? "Fait. Prochaine étape : « Répartir les convoqués sur les créneaux » avec la liste complémentaire, puis la campagne « Liste complémentaire »."
      : "Aperçu seulement : rien n'est écrit."}));
  }

  function apercuRepecher() {
    var p = paramsRepechage();
    api("POST", "/decisions/repecher", Object.assign({appliquer: false}, p)).then(function (r) {
      if (!r.ok) { toast("error", message(r)); return; }
      afficherRepechage(r);
      apercuRepechage = JSON.stringify(p);
      $("fa-rp-appliquer").disabled = !r.candidats.length;
    });
  }

  function appliquerRepecher() {
    var p = paramsRepechage();
    if (apercuRepechage !== JSON.stringify(p)) { toast("warning", "Faites d'abord l'aperçu."); return; }
    modale("Passer en liste complémentaire",
      el("p", {text: "Les candidats de l'aperçu passent de « non retenu » à « liste complémentaire », sans créneau. Aucun e-mail ne part ici."}),
      "Passer en liste complémentaire").then(function (ok) {
      if (!ok) return;
      $("fa-rp-appliquer").disabled = true;
      api("POST", "/decisions/repecher", Object.assign({appliquer: true}, p)).then(function (r) {
        if (!r.ok) { toast("error", message(r)); return; }
        afficherRepechage(r);
        apercuRepechage = null;
        toast("success", pluriel(r.modifies, "candidat") + " en liste complémentaire.");
        chargerCandidats();
      });
    });
  }

  var apercuSeuilsFait = null;

  function seuilsSaisis() {
    return {initiale: Number($("fa-s-initiale").value), complementaire: Number($("fa-s-comp").value)};
  }

  function seuilsValides(s) {
    return $("fa-s-initiale").value !== "" && $("fa-s-comp").value !== "" &&
      isFinite(s.initiale) && isFinite(s.complementaire) && s.complementaire >= 0 &&
      s.initiale <= 100 && s.complementaire <= s.initiale;
  }

  function afficherSeuils(r, s, applique) {
    var z = vider($("fa-s-res"));
    z.appendChild(el("div", {"class": "fa-kpis"}, [
      kpi(r.convoque, DECISIONS.convoque + " (>= " + fmtNum(s.initiale) + ")"),
      kpi(r.complementaire, DECISIONS.complementaire + " (>= " + fmtNum(s.complementaire) + ")"),
      kpi(r.non_retenu, DECISIONS.non_retenu),
      kpi(r.sans_test, "sans test clos (à décider à la main)")]));
    z.appendChild(el("p", {"class": "fa-muted", text: applique
      ? "Décisions écrites. Attribuez ensuite les créneaux : « Répartir les convoqués sur les créneaux » ci-dessous, ou dans la fiche du candidat."
      : "Aperçu seulement : rien n'est écrit."}));
  }

  function apercuSeuils() {
    var s = seuilsSaisis();
    if (!seuilsValides(s)) { toast("warning", ERREURS.seuils_invalides); return; }
    api("POST", "/decisions/seuils", {initiale: s.initiale, complementaire: s.complementaire, appliquer: false}).then(function (r) {
      if (!r.ok) { toast("error", message(r)); return; }
      apercuSeuilsFait = {initiale: s.initiale, complementaire: s.complementaire, n: r};
      afficherSeuils(r, s, false);
      $("fa-s-appliquer").disabled = !(r.convoque + r.complementaire + r.non_retenu);
    });
  }

  function appliquerSeuils() {
    var s = seuilsSaisis(), a = apercuSeuilsFait;
    if (!a || a.initiale !== s.initiale || a.complementaire !== s.complementaire) {
      toast("warning", "Faites d'abord l'aperçu de ces seuils.");
      $("fa-s-appliquer").disabled = true;
      return;
    }
    var n = a.n;
    var contenu = el("div", null, [
      el("p", {text: "Décisions écrites pour les seuls candidats sans décision dont le test est clos :"}),
      el("ul", null, [el("li", {text: pluriel(n.convoque, "candidat") + " en liste initiale"}),
        el("li", {text: pluriel(n.complementaire, "candidat") + " en liste complémentaire"}),
        el("li", {text: pluriel(n.non_retenu, "candidat") + " non retenu" + (n.non_retenu > 1 ? "s" : "")})]),
      el("p", {"class": "fa-muted", text: "Aucun e-mail ne part ici. Chaque décision se corrige ensuite dans la fiche du candidat."})]);
    modale("Appliquer les décisions par score", contenu, "Appliquer").then(function (ok) {
      if (!ok) return;
      $("fa-s-appliquer").disabled = true;
      api("POST", "/decisions/seuils", {initiale: s.initiale, complementaire: s.complementaire, appliquer: true}).then(function (r) {
        apercuSeuilsFait = null;
        if (!r.ok) { toast("error", message(r)); return; }
        afficherSeuils(r, s, true);
        toast("success", (r.convoque + r.complementaire + r.non_retenu) + " décision(s) enregistrée(s).");
        chargerCandidats();
      });
    });
  }

  // --- Repartition des convoques sur les creneaux (selon leurs voeux) ------------------------

  var apercuRepartition = null;

  // Une partie du rapport : convoques (sur les places) ou liste complementaire (sur la reserve)
  function partieRepartition(r, reserve, applique) {
    var tb = el("tbody");
    r.creneaux.forEach(function (c) {
      var lim = reserve ? c.reserve : c.places, apres = c.avant + c.ajoutes;
      tb.appendChild(el("tr", null, [el("td", {text: c.libelle}), el("td", {text: c.voeu ? VOEUX[c.voeu] : "aucun"}),
        el("td", {"class": "fa-num", text: String(c.avant)}),
        el("td", {"class": "fa-num", text: String(c.voeu1)}), el("td", {"class": "fa-num", text: String(c.voeu2)}),
        el("td", {"class": "fa-num" + (c.forces ? " fa-plein" : ""), text: String(c.forces)}),
        el("td", {"class": "fa-num" + (apres >= lim ? " fa-plein" : ""), text: apres + " / " + lim})]));
    });
    var qui = reserve ? "complémentaire" : "convoqué";
    return el("div", null, [
      el("h3", {text: reserve ? "Liste complémentaire (réserve de chaque créneau)" : "Liste initiale (places)"}),
      el("div", {"class": "fa-kpis"}, [kpi(r.candidats, qui + "s sans créneau avant"),
        kpi(r.places, applique ? "placés" : "à placer"),
        kpi(r.forces.length, "hors vœux (à prévenir)", r.forces.length > 0),
        kpi(r.non_places.length, "non placés", r.non_places.length > 0)]),
      el("div", {"class": "fa-table-wrap fa-rep-wrap"}, [el("table", {"class": "fa-table fa-rep-table"}, [
        el("thead", null, [el("tr", null, [el("th", {text: "Créneau"}), el("th", {text: "Vœu"}),
          el("th", {"class": "fa-num", text: "Avant"}), el("th", {"class": "fa-num", text: "Vœu 1"}),
          el("th", {"class": "fa-num", text: "Vœu 2"}), el("th", {"class": "fa-num", text: "Forcés"}),
          el("th", {"class": "fa-num", text: reserve ? "Après / réserve" : "Après / places"})])]), tb])]),
      listeRapport("Placés hors de leurs vœux (à prévenir)", r.forces, function (x) {
        return x.nom + " " + x.prenom + " : vœux " + (texteVoeux(x, false) || "aucun") + " -> " + x.creneau_libelle;
      }),
      listeRapport("Non placés (à placer à la main dans leur fiche)", r.non_places, function (x) {
        return x.nom + " " + x.prenom + (x.final === null ? " (sans score)" : " (" + fmtNum(x.final) + ")") +
          " : " + MOTIFS_NON_PLACE[x.motif] + " ; vœux " + (texteVoeux(x, false) || "aucun");
      })]);
  }

  function afficherRepartition(r, applique) {
    var z = vider($("fa-rep-res"));
    z.appendChild(partieRepartition(r, false, applique));
    if (r.complementaires) z.appendChild(partieRepartition(r.complementaires, true, applique));
    z.appendChild(el("p", {"class": "fa-muted", text: applique
      ? "Créneaux écrits (fictifs exclus du décompte). Aucun e-mail ne part ici."
      : "Aperçu seulement : rien n'est écrit. Les places prises par des candidats fictifs ne sont pas comptées."}));
  }

  function optionsRepartition() {
    return {ordre: $("fa-rep-ordre").value, complementaires: $("fa-rep-comp").checked};
  }

  function nbPlaces(r) { return r.places + (r.complementaires ? r.complementaires.places : 0); }

  function apercuRepartir() {
    var o = optionsRepartition();
    api("POST", "/creneaux/repartir", {ordre: o.ordre, complementaires: o.complementaires, appliquer: false}).then(function (r) {
      if (!r.ok) { toast("error", message(r)); return; }
      apercuRepartition = {ordre: o.ordre, complementaires: o.complementaires, n: r};
      afficherRepartition(r, false);
      $("fa-rep-appliquer").disabled = !nbPlaces(r);
    });
  }

  function appliquerRepartir() {
    var o = optionsRepartition(), a = apercuRepartition;
    if (!a || a.ordre !== o.ordre || a.complementaires !== o.complementaires) {
      toast("warning", "Faites d'abord l'aperçu de cette répartition.");
      $("fa-rep-appliquer").disabled = true;
      return;
    }
    var n = a.n, lc = n.complementaires;
    var lignes = [el("li", {text: pluriel(n.places, "convoqué") + " sans créneau recevront un créneau (" +
      (o.ordre === "score" ? "par score final décroissant" : "par nom puis prénom") + "), dont " +
      n.forces.length + " hors de leurs vœux."})];
    if (n.non_places.length) lignes.push(el("li", {text: pluriel(n.non_places.length, "convoqué") + " resteront sans créneau."}));
    if (lc) {
      lignes.push(el("li", {text: pluriel(lc.places, "complémentaire") + " recevront un créneau de réserve (par score final décroissant), dont " +
        lc.forces.length + " hors de leurs vœux."}));
      if (lc.non_places.length) lignes.push(el("li", {text: pluriel(lc.non_places.length, "complémentaire") + " resteront sans créneau de réserve."}));
    }
    var contenu = el("div", null, [el("ul", null, lignes),
      el("p", {"class": "fa-muted", text: "Un créneau déjà attribué n'est jamais changé. Aucun e-mail ne part ici."})]);
    modale("Répartir sur les créneaux", contenu, "Répartir").then(function (ok) {
      if (!ok) return;
      $("fa-rep-appliquer").disabled = true;
      api("POST", "/creneaux/repartir", {ordre: o.ordre, complementaires: o.complementaires, appliquer: true}).then(function (r) {
        apercuRepartition = null;
        if (!r.ok) { toast("error", message(r)); return; }
        afficherRepartition(r, true);
        toast("success", pluriel(nbPlaces(r), "créneau") + " attribué(s).");
        chargerCandidats();
      });
    });
  }

  function fermerDetail() {
    ouvert = null;
    $("fa-detail").hidden = true;
    corpsTableau();
  }

  function reinitialiser(id, c) {
    var ta = el("textarea", {maxlength: "500", placeholder: "Ex. coupure réseau signalée par e-mail le..."});
    var err = el("p", {"class": "fa-ko"});
    var contenu = el("div", null, [
      el("p", {text: "La tentative de " + c.prenom + " " + c.nom + " sera conservée (consultable) et le candidat pourra recommencer de zéro. Action journalisée."}),
      el("label", {"class": "fa-field"}, ["Motif (obligatoire)", ta]), err]);
    (function demander() {
      modale("Réinitialiser la tentative", contenu, "Réinitialiser", "fa-danger").then(function (ok) {
        if (!ok) return;
        if (!ta.value.trim()) { err.textContent = ERREURS.motif_requis; demander(); return; }
        api("POST", "/candidat/" + encodeURIComponent(id) + "/reinitialiser", {motif: ta.value.trim()}).then(function (r) {
          if (!r.ok) { toast("error", message(r)); return; }
          toast("success", "Tentative réinitialisée.");
          chargerCandidats();
          ouvrirDetail(id);
        });
      });
    })();
  }

  // --- Campagne -----------------------------------------------------------------------

  function kpi(v, libelle, mauvais, actif) {
    return el("div", {"class": "fa-kpi" + (mauvais ? " is-bad" : "") + (actif ? " is-on" : "")},
              [el("b", {text: v === null || v === undefined ? "-" : String(v)}), el("span", {text: libelle})]);
  }

  // Gabarits enregistres par type d'e-mail (invitation, convocation, complementaire, refus)
  var gabarits = null;
  var typeCourant = "invitation";
  var gabaritEnregistre = {objet: "", corps: ""};
  var VARIABLES = {
    invitation: ["{prenom}", "{nom}", "{lien}", "{date_limite}", "{contact}"],
    convocation: ["{prenom}", "{nom}", "{creneau}", "{lien_convocation}", "{contact}"],
    complementaire: ["{prenom}", "{nom}", "{creneau}", "{contact}"],
    refus: ["{prenom}", "{nom}", "{contact}"]
  };
  var CIBLES_FIXES = {
    convocation: "Cible : liste initiale avec un créneau attribué, pas encore convoqués.",
    complementaire: "Cible : liste complémentaire pas encore prévenue.",
    refus: "Cible : non retenus pas encore prévenus."
  };

  function gabaritModifie() {
    var g = gabaritSaisi();
    return g.objet !== gabaritEnregistre.objet || g.corps !== gabaritEnregistre.corps;
  }

  function majBoutonEssai() {
    var modifie = gabarits !== null && gabaritModifie();
    $("fa-essai").disabled = modifie;
    $("fa-essai").title = modifie ? "Enregistrez le gabarit : l'essai envoie le gabarit enregistré, pas le texte modifié." : "";
  }

  function cibleCourante() { return typeCourant === "invitation" ? $("fa-cible").value : typeCourant; }

  function reinitCompte() {
    compte = null;
    $("fa-lancer").disabled = true;
    $("fa-compte-cible").textContent = "Comptez d'abord les destinataires. Les candidats fictifs ne reçoivent jamais rien.";
  }

  function afficherType() {
    var g = (gabarits || {})[typeCourant] || {objet: "", corps: ""};
    $("fa-g-type").value = typeCourant;
    $("fa-g-objet").value = g.objet || "";
    $("fa-g-corps").value = g.corps || "";
    gabaritEnregistre = {objet: $("fa-g-objet").value, corps: $("fa-g-corps").value};
    var v = vider($("fa-g-variables"));
    v.appendChild(document.createTextNode("Variables : "));
    VARIABLES[typeCourant].forEach(function (x) { v.appendChild(el("code", {text: x})); v.appendChild(document.createTextNode(" ")); });
    v.appendChild(document.createTextNode(typeCourant === "invitation"
      ? ". Texte brut ; la version HTML est produite automatiquement (paragraphes, liens)."
      : ". Remplacez chaque « [à compléter] » : l'envoi est refusé tant qu'il en reste un."));
    var fixe = $("fa-cible-fixe");
    $("fa-cible").hidden = typeCourant !== "invitation";
    fixe.hidden = typeCourant === "invitation";
    fixe.textContent = CIBLES_FIXES[typeCourant] || "";
    document.querySelectorAll("#fa-effectifs .fa-kpi").forEach(function (k) {
      k.classList.toggle("is-on", k.getAttribute("data-type") === typeCourant);
    });
    reinitCompte();
    majBoutonEssai();
    apercu();
  }

  function chargerGabarit() {
    chargerEffectifs();
    if (gabarits) return;
    api("GET", "/reglages").then(function (d) {
      if (!d.ok) return;
      gabarits = d.gabarits || {invitation: d.gabarit};
      afficherType();
    });
  }

  function changerType() {
    var nouveau = $("fa-g-type").value;
    if (nouveau === typeCourant) return;
    if (!gabaritModifie()) { typeCourant = nouveau; afficherType(); return; }
    $("fa-g-type").value = typeCourant;
    modale("Modifications non enregistrées", el("p", {text: "Le gabarit « " + TYPES_EMAIL[typeCourant] +
      " » a été modifié sans être enregistré. Abandonner ces modifications ?"}), "Abandonner", "fa-danger").then(function (ok) {
      if (!ok) return;
      typeCourant = nouveau;
      afficherType();
    });
  }

  function chargerEffectifs() {
    return api("GET", "/campagne/effectifs").then(function (d) {
      if (!d.ok) return;
      var e = d.effectifs, z = vider($("fa-effectifs"));
      [["invitation", e.non_invites, "jamais invités"], ["invitation", e.relance_non_commences, "relance possible"],
       ["convocation", e.convocation, "convocations à envoyer"], ["complementaire", e.complementaire, "liste complémentaire à prévenir"],
       ["refus", e.refus, "refus à envoyer"]].forEach(function (x) {
        var k = kpi(x[1], x[2], false, x[0] === typeCourant);
        k.setAttribute("data-type", x[0]);
        z.appendChild(k);
      });
      var w = vider($("fa-sans-creneau"));
      if (e.convoques_sans_creneau) {
        w.appendChild(el("div", {"class": "fa-banner fa-warn"}, [icone("warning"),
          el("span", {text: pluriel(e.convoques_sans_creneau, "convoqué") + " sans créneau, non inclus dans la convocation : " +
            "attribuez-leur un créneau (fiche du candidat, onglet Candidats)."})]));
      }
      var wl = vider($("fa-sans-lp"));
      if (e.convoques_sans_laissez_passer) {
        wl.appendChild(el("div", {"class": "fa-banner fa-warn"}, [icone("warning"),
          el("span", {text: pluriel(e.convoques_sans_laissez_passer, "convoqué") + " sans laissez-passer Asker, non inclus dans la convocation " +
            "(le gabarit cite {lien_convocation}) : synchronisez leur créneau (onglet Candidats, bloc « Laissez-passer Asker »)."})]));
      }
    });
  }

  function gabaritSaisi() { return {objet: $("fa-g-objet").value, corps: $("fa-g-corps").value}; }

  function apercu() {
    var g = gabaritSaisi();
    g.type = typeCourant;
    api("POST", "/gabarit/apercu", g).then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      $("fa-apercu-objet").textContent = "Objet : " + d.objet;
      $("fa-apercu-objet").classList.remove("fa-muted");
      $("fa-apercu").srcdoc = '<!doctype html><meta charset="utf-8"><body style="margin:12px">' + d.html + "</body>";
    });
  }

  function enregistrerGabarit() {
    var g = gabaritSaisi(), typ = typeCourant;
    g.type = typ;
    api("PUT", "/gabarit", g).then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      gabarits[typ] = {objet: d.gabarit.objet, corps: d.gabarit.corps};
      if (typ === typeCourant) gabaritEnregistre = gabaritSaisi();
      majBoutonEssai();
      toast("success", "Gabarit « " + TYPES_EMAIL[typ] + " » enregistré.");
      apercu();
    });
  }

  function essai() {
    var a = $("fa-essai-adresse").value.trim();
    if (!a) { toast("warning", ERREURS.adresse_invalide); return; }
    if (gabaritModifie()) { toast("warning", "Enregistrez le gabarit avant l'essai : il envoie le gabarit enregistré."); return; }
    $("fa-essai").disabled = true;
    var typ = typeCourant;
    api("POST", "/campagne/essai", {adresse: a, type: typ}).then(function (d) {
      majBoutonEssai();
      if (!d.ok) { toast("error", message(d)); return; }
      toast("success", "Essai « " + TYPES_EMAIL[typ] + " » envoyé à " + a + " (gabarit enregistré).");
    });
  }

  var compte = null;
  function compter() {
    $("fa-lancer").disabled = true;
    compte = null;
    var cible = cibleCourante();
    return api("POST", "/campagne/compter", {cible: cible}).then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      if (cible !== cibleCourante()) return;
      compte = {cible: cible, n: d.n};
      $("fa-compte-cible").textContent = d.n + " destinataire" + (d.n > 1 ? "s" : "") + " (fictifs et validés d'office exclus)." +
        (d.sans_creneau ? " " + pluriel(d.sans_creneau, "convoqué") + " sans créneau, non inclus." : "") +
        (d.sans_laissez_passer ? " " + pluriel(d.sans_laissez_passer, "convoqué") + " sans laissez-passer Asker, non inclus." : "");
      $("fa-lancer").disabled = d.n === 0;
    });
  }

  function lancer() {
    if (!compte || compte.cible !== cibleCourante()) { compter(); return; }
    if (gabaritModifie()) { toast("warning", "Enregistrez le gabarit avant l'envoi : il part tel qu'enregistré."); return; }
    var n = compte.n;
    var libelle = compte.cible === "non_invites" ? "invitation" : compte.cible === "relance_non_commences" ? "relance"
      : TYPES_EMAIL[compte.cible].toLowerCase();
    var contenu = el("div", null, [
      el("p", null, ["Envoi de l'e-mail « ", el("b", {text: libelle}), " » à :"]),
      el("p", {"class": "fa-big", text: n + " candidat" + (n > 1 ? "s" : "")}),
      el("p", {"class": "fa-muted", text: "Un e-mail par destinataire, un toutes les quelques secondes (réglages). Vérifiez le gabarit et l'envoi d'essai avant."})]);
    modale("Confirmer l'envoi", contenu, "Envoyer à " + n + " candidat" + (n > 1 ? "s" : "")).then(function (ok) {
      if (!ok) return;
      api("POST", "/campagne/lancer", {cible: compte.cible, confirmation_n: n}).then(function (d) {
        if (d._status === 409) {
          toast("warning", "Le nombre de destinataires a changé (" + d.n + ") : vérifiez puis relancez.");
          compter(); return;
        }
        if (!d.ok) { toast("error", message(d)); return; }
        toast("success", d.planifies + " e-mail(s) mis en file" + (d.invalides ? ", " + d.invalides + " adresse(s) invalide(s) ignorée(s)" : "") + ".");
        compte = null;
        $("fa-lancer").disabled = true;
        afficherEtat(d.etat);
        chargerEffectifs();
      });
    });
  }

  function afficherEtat(e) {
    if (!e) return;
    var z = vider($("fa-etat"));
    z.appendChild(kpi(e.en_file, "en file"));
    z.appendChild(kpi(e.envoyes, "envoyés"));
    z.appendChild(kpi(e.echecs, "échecs", e.echecs > 0));
    z.appendChild(kpi(e.actif ? "en marche" : "à l'arrêt", "fil d'envoi", false, e.actif));
    z.appendChild(kpi(e.arretee ? "oui" : "non", "campagne arrêtée", e.arretee));
    $("fa-renvoyer").disabled = !e.echecs;
    $("fa-arreter").disabled = e.arretee && !e.actif;
    $("fa-reprendre").disabled = !e.arretee && (e.actif || !e.en_file);
  }

  function chargerEtat() {
    return api("GET", "/campagne/etat").then(function (d) { if (d.ok) afficherEtat(d.etat); });
  }

  function actionCampagne(chemin, texteOk) {
    return api("POST", "/campagne/" + chemin, {}).then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      toast("success", texteOk(d));
      afficherEtat(d.etat);
    });
  }

  function renvoyer() {
    modale("Renvoyer les échecs", el("p", {text: "Les e-mails en échec repassent en file et partiront au rythme réglé."}), "Renvoyer")
      .then(function (ok) {
        if (ok) actionCampagne("renvoyer-echecs", function (d) { return d.n + " e-mail(s) remis en file."; });
      });
  }

  // --- Resultats -------------------------------------------------------------------------

  var graphiques = [];
  var moyennes = {};
  function chargerStats() {
    chargerListeResultats();
    api("GET", "/stats").then(function (s) {
      if (!s.ok) { toast("error", message(s)); return; }
      moyennes = s.moyennes || {};
      if (fiche.t) afficherFiche();
      var z = vider($("fa-kpis"));
      z.appendChild(kpi(s.inscrits, "inscrits"));
      z.appendChild(kpi(s.invites, "invités (e-mail parti)"));
      z.appendChild(kpi(s.commences, "ont commencé"));
      z.appendChild(kpi(s.en_cours, "en cours"));
      z.appendChild(kpi(s.termines, "terminés"));
      z.appendChild(kpi(s.interrompus, "interrompus"));
      z.appendChild(kpi(s.temps_moyen_s === null ? null : fmtDuree(s.temps_moyen_s), "temps moyen"));
      graphiques.forEach(function (g) { g.destroy(); });
      graphiques = [];
      var zc = vider($("fa-charts"));
      var tranches = [];
      for (var i = 0; i < 10; i++) tranches.push(i * 10 + "-" + (i === 9 ? 100 : i * 10 + 9));
      EPREUVES.forEach(function (e) {
        var canvas = el("canvas", {"aria-label": "Distribution des scores, " + NOMS[e], role: "img"});
        var n = s.distribution[e].reduce(function (a, b) { return a + b; }, 0);
        zc.appendChild(el("div", null, [el("h3", {text: NOMS[e] + " (" + n + " noté" + (n > 1 ? "s" : "") + ")"}),
          el("div", {"class": "fa-chart"}, [canvas])]));
        if (typeof Chart === "undefined") return;
        graphiques.push(new Chart(canvas, {
          type: "bar",
          data: {labels: tranches, datasets: [{label: "Candidats", data: s.distribution[e],
                 backgroundColor: "#2563eb", borderRadius: 3}]},
          options: {responsive: true, maintainAspectRatio: false, animation: false,
                    plugins: {legend: {display: false}},
                    scales: {y: {beginAtZero: true, ticks: {precision: 0}}, x: {grid: {display: false}}}}
        }));
      });
    });
  }

  // --- Resultat d'un candidat ---------------------------------------------------------------
  // Fiche lisible d'une tentative (active ou reinitialisee) : score par epreuve face a la
  // moyenne des vrais candidats, ce qui s'est passe en clair, alertes. Le detail brut
  // (enonce, actions, corrige) reste dans le panneau « Toutes les réponses ».

  var DRAPEAUX_FR = {
    abandon: "abandonnée", expiree: "temps dépassé", doublon: "réponse envoyée deux fois",
    horodatage_incoherent: "horodatage incohérent", action_inconnue: "réponse hors parcours",
    incident_echu: "envoi après l'échéance", incident_deja_attribue: "incident déjà attribué",
    moyen_occupe: "moyen pas disponible", incident_en_attente: "envoi pendant un mauvais moyen en route", passee: "passée (compte test)", chemin_impossible: "chemin impossible", incoherente: "incohérence"
  };
  var fiche = {id: null, essais: [], t: null};

  function resume(e, ep) {
    if (!ep || ep.etat === "a_faire") return "Pas encore faite.";
    if (ep.etat === "en_cours") return "En cours.";
    if (ep.etat === "passee") return "Passée (compte test).";
    var d = ep.detail || {}, s = "";
    if (e === "radio") {
      s = d.pris_a_raison + "/" + d.nb_pour_moi + " messages pour lui pris, " + d.pris_a_tort + " pris à tort, " +
        d.manques + " manqué" + (d.manques > 1 ? "s" : "") + ", " + d.priorites_rapides + " PRIORITÉ prise(s) à temps.";
    } else if (e === "appel") {
      s = d.points + "/" + d.max + " points sur les deux appels (" + pluriel(d.repondues, "réponse") + " sur son parcours).";
    } else if (e === "mc") {
      s = d.champs_justes + "/" + d.max + " champs justes sur les fiches.";
    } else if (e === "patrouilles") {
      var inc = d.detail_incidents || [];
      var relais = inc.filter(function (i) { return i.statut === "traite" && i.relais; }).length;
      s = d.traites + "/" + inc.length + " incidents traités à temps, dont " + d.plus_proches +
        " avec le moyen le plus proche ; " + pluriel(d.erreurs, "erreur") + " de moyen, " + d.manques + " manqué(s)" +
        (relais ? " ; Patrouille envoyée en relais d'un Secours indisponible." : ".");
    } else if (e === "acces") {
      s = d.bonnes + "/" + d.nb + " bonnes décisions" + (d.tardives ? ", " + d.tardives + " trop tardive(s)" : "") + ".";
    } else if (e === "logique") {
      s = d.bonnes + "/" + d.nb + " bonnes réponses.";
    } else if (e === "situations") {
      s = d.points + "/" + d.max + " points (" + pluriel(d.repondues, "réponse") + ").";
    }
    if (s.indexOf("undefined") >= 0) s = "";
    return (ep.etat === "abandonnee" ? "Abandonnée. " : "") + s;
  }

  function barre(score, moy) {
    var borne = function (v) { return Math.max(0, Math.min(100, v)) + "%"; };
    var v = el("span", {"class": "fa-bar-v" + (score < 50 ? " is-low" : "")});
    v.style.width = borne(score);  // CSSOM, pas d'attribut style (CSP)
    var b = el("div", {"class": "fa-bar", title: "Score " + score + (moy === null || moy === undefined ? "" : ", moyenne " + fmtNum(moy))}, [v]);
    if (moy !== null && moy !== undefined) {
      var m = el("i", {"class": "fa-bar-m"});
      m.style.left = borne(moy);
      b.appendChild(m);
    }
    return b;
  }

  function afficherFiche() {
    var z = vider($("fa-r-fiche")), t = fiche.t;
    if (!t) return;
    var duree = t.debut && t.fin ? fmtDuree((new Date(t.fin) - new Date(t.debut)) / 1000) : "";
    var g = t.global, mg = moyennes.global;
    z.appendChild(el("div", {"class": "fa-r-tete"}, [
      el("div", {"class": "fa-r-global"}, [el("b", {text: g === null || g === undefined ? "-" : fmtNum(g)}),
        el("span", {text: "score global / 100" + (mg === null || mg === undefined ? "" : " · moyenne " + fmtNum(mg))})]),
      dl([["Statut", pill(t.statut)], ["Début", fmtDate(t.debut)], ["Durée", duree],
          ["Coefficient", t.coef && t.coef !== 1 ? "x " + fmtNum(t.coef) + " (aménagement)" : "1"],
          ["Reprises", String(t.reprises || 0)]])]));
    var tb = el("tbody");
    EPREUVES.forEach(function (e) {
      var ep = (t.epreuves || {})[e] || {};
      var note = typeof ep.score === "number" && (ep.etat === "terminee" || ep.etat === "abandonnee") ? ep.score : null;
      var moy = moyennes[e];
      tb.appendChild(el("tr", null, [
        el("th", {scope: "row", text: NOMS[e]}),
        el("td", {"class": "fa-num", text: note === null ? "-" : String(note)}),
        el("td", {"class": "fa-r-barre"}, [note === null ? null : barre(note, moy)]),
        el("td", {"class": "fa-num fa-muted", text: moy === null || moy === undefined ? "-" : fmtNum(moy)}),
        el("td", {text: resume(e, ep)}),
        el("td", null, (ep.drapeaux || []).map(function (f) { return el("span", {"class": "fa-flag", text: DRAPEAUX_FR[f] || f}); }))]));
    });
    z.appendChild(el("div", {"class": "fa-table-wrap fa-r-wrap"}, [el("table", {"class": "fa-table fa-r-table"}, [
      el("thead", null, [el("tr", null, [el("th", {text: "Épreuve"}), el("th", {"class": "fa-num", text: "Score"}),
        el("th", {text: ""}), el("th", {"class": "fa-num", text: "Moyenne"}), el("th", {text: "Ce qui s'est passé"}),
        el("th", {text: "Alertes"})])]), tb])]));
  }

  function aDesScores(t) {
    return EPREUVES.some(function (e) { var ep = (t.epreuves || {})[e]; return ep && typeof ep.score === "number"; });
  }

  function choisirCandidat(id) {
    fiche = {id: id || null, essais: [], t: null};
    var zt = $("fa-r-tentative");
    zt.hidden = true;
    $("fa-r-detail").disabled = !id;
    var z = vider($("fa-r-fiche"));
    if (!id) return;
    z.appendChild(el("p", {"class": "fa-muted", text: "Chargement..."}));
    api("GET", "/tentative/" + encodeURIComponent(id)).then(function (d) {
      if (fiche.id !== id) return;
      vider(z);
      if (!d.ok) { z.appendChild(el("p", {text: message(d)})); return; }
      var essais = [];
      if (d.tentative) essais.push({t: d.tentative, lib: "Tentative en cours de validité"});
      (d.historique || []).slice().reverse().forEach(function (h) {
        essais.push({t: h, lib: "Réinitialisée, commencée le " + fmtDate(h.debut)});
      });
      if (!essais.length) { z.appendChild(el("p", {"class": "fa-muted", text: "Aucune tentative."})); return; }
      fiche.essais = essais;
      var k = 0;
      for (var i = 0; i < essais.length; i++) if (aDesScores(essais[i].t)) { k = i; break; }
      vider(zt);
      essais.forEach(function (x, i) { zt.appendChild(el("option", {value: String(i), text: x.lib})); });
      zt.value = String(k);
      zt.hidden = essais.length < 2;
      fiche.t = essais[k].t;
      afficherFiche();
    });
  }

  function chargerListeResultats() {
    api("GET", "/candidats?fictifs=1").then(function (d) {
      if (!d.ok) return;
      var sel = $("fa-r-candidat"), garde = sel.value;
      vider(sel).appendChild(el("option", {value: "", text: "Choisir un candidat..."}));
      d.candidats.filter(function (l) { return l.statut !== "non_commence" || l.fictif; }).forEach(function (l) {
        var note = l.global === null || l.global === undefined ? "" : " · " + fmtNum(l.global) + "/100";
        sel.appendChild(el("option", {value: l.id, text: (l.nom + " " + l.prenom).trim() + " (" + l.email + ")" + note +
          " · " + (STATUTS[l.statut] || l.statut) + (l.fictif ? " · fictif" : "")}));
      });
      if (garde && sel.querySelector('option[value="' + garde + '"]')) sel.value = garde;
    });
  }

  // --- Reglages ---------------------------------------------------------------------------

  function chargerReglages(garderCreneaux) {
    api("GET", "/reglages").then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      if (!garderCreneaux) { chargerCreneaux(d.creneaux || []); chargerReferentiel(); }
      var r = d.reglages, f = $("fa-reglages");
      f.ouverture.value = r.ouverture_paris || "";
      f.fermeture.value = r.fermeture_paris || "";
      f.coef_amenagement.value = r.coef_amenagement;
      f.debit_envoi_s.value = r.debit_envoi_s;
      f.reply_to.value = r.reply_to || "";
      f.contact_rgpd.value = r.contact_rgpd || "";
      f.expediteur_nom.value = r.expediteur_nom || "";
      var z = vider($("fa-ponds"));
      EPREUVES.forEach(function (e) {
        z.appendChild(el("label", null, [NOMS[e], el("input", {type: "number", min: "0", step: "0.5",
          name: "pond_" + e, value: String((r.ponderations || {})[e] === undefined ? 1 : r.ponderations[e]), required: true})]));
      });
      $("fa-conservation").textContent = "Conservation des données jusqu'au 30/01/2027 : purge manuelle de la campagne après la sélection (rappel affiché à partir du 23/01/2027).";
    });
  }

  function enregistrerReglages(ev) {
    ev.preventDefault();
    var f = ev.target;
    var p = {};
    EPREUVES.forEach(function (e) { p[e] = Number(f["pond_" + e].value); });
    var corps = {ouverture: f.ouverture.value, fermeture: f.fermeture.value,
                 coef_amenagement: Number(f.coef_amenagement.value), debit_envoi_s: Number(f.debit_envoi_s.value),
                 reply_to: f.reply_to.value.trim(), contact_rgpd: f.contact_rgpd.value.trim(),
                 expediteur_nom: f.expediteur_nom.value, ponderations: p};
    api("PUT", "/reglages", corps).then(function (d) {
      if (!d.ok) { toast("error", message(d)); return; }
      toast("success", "Réglages enregistrés.");
      chargerReglages(true);
    });
  }

  // --- Creneaux de selection (reglages) -------------------------------------------------------
  // Edites dans la page puis enregistres d'un bloc (PUT /reglages {creneaux}). Un creneau
  // attribue ne se supprime pas (le serveur refuse aussi : creneau_utilise).

  var creneauxEdit = [];
  // Referentiel Asker (sites, postes, lieux) : null (pas lu), {masque: true} (pont non
  // configure : interface Asker masquee), {erreur: texte} (Asker injoignable : lieux gardes
  // tels quels, non modifiables) ou la reponse du relais.
  var referentiel = null;

  function chargerReferentiel() {
    return api("GET", "/asker/referentiel").then(function (d) {
      if (d.ok) referentiel = d;
      else if (d.error === "asker_non_configure") referentiel = {masque: true};
      else referentiel = {erreur: message(d)};
      var info = $("fa-cr-asker-info");
      info.hidden = !referentiel.erreur;
      info.textContent = referentiel.erreur ? "Lieux Asker non modifiables pour l'instant : " + referentiel.erreur : "";
      dessinerCreneaux();
    });
  }

  function askerActif() { return referentiel && !referentiel.masque && !referentiel.erreur; }

  function copieAsker(a) {
    if (!a) return null;
    return {site_id: a.site_id || null, poste_ids: (a.poste_ids || []).slice(), lieu_id: a.lieu_id || null,
            parking_cle: a.parking_cle || null};
  }

  function chargerCreneaux(liste) {
    creneauxEdit = liste.map(function (c) {
      var cr = {id: c.id, libelle: c.libelle || "", places: c.places, attribues: c.attribues || 0, voeu: c.voeu || null,
                reserve: c.reserve === undefined || c.reserve === null ? 6 : c.reserve,
                reserve_attribuee: c.reserve_attribuee || 0, du: c.du || "", de: c.de || "", a: c.a || "",
                asker: copieAsker(c.asker), autoDu: false, autoDe: false};
      // Pre-remplissage depuis le libelle, jamais par-dessus une saisie enregistree
      if (!cr.du && c.du_deduit) { cr.du = c.du_deduit; cr.autoDu = true; }
      if (!cr.de && c.de_deduit) { cr.de = c.de_deduit; cr.autoDe = true; }
      return cr;
    });
    dessinerCreneaux();
  }

  // Meme regle que store.horaire_du_libelle (le serveur fait foi) : « samedi 12 décembre
  // 2026 à 8h30 » -> {du: "2026-12-12", de: "08:30"} ; 12/12/2026 ; « 14 h », « 8 h 30 ».
  var MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
              "octobre", "novembre", "decembre"];
  function deux(n) { return (n < 10 ? "0" : "") + n; }
  function horaireDuLibelle(lib) {
    var t = " " + (lib || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()
      .replace(/[^a-z0-9]+/g, " ").trim() + " ";
    var out = {du: null, de: null}, j, mo, an;
    var m = new RegExp("(?:^|[^0-9])(\\d{1,2}) (" + MOIS.join("|") + ") (\\d{4})(?![0-9])").exec(t);
    if (m) { j = Number(m[1]); mo = MOIS.indexOf(m[2]) + 1; an = Number(m[3]); }
    else {
      m = /(?:^|[^0-9])(\d{1,2}) (\d{1,2}) (\d{4})(?![0-9])/.exec(t);
      if (m) { j = Number(m[1]); mo = Number(m[2]); an = Number(m[3]); }
    }
    if (m) {
      var d = new Date(Date.UTC(an, mo - 1, j));
      if (d.getUTCFullYear() === an && d.getUTCMonth() === mo - 1 && d.getUTCDate() === j) {
        out.du = an + "-" + deux(mo) + "-" + deux(j);
      }
    }
    var reste = m ? t.slice(m.index + m[0].length) : t;
    var h = /(?:^|[^0-9])(\d{1,2}) ?h(?: ?(\d{2}))?(?![a-z0-9])/.exec(reste);
    if (h && Number(h[1]) < 24 && Number(h[2] || 0) < 60) out.de = deux(Number(h[1])) + ":" + deux(Number(h[2] || 0));
    return out;
  }

  function optionsSelect(sel, items, valeur, vide) {
    vider(sel);
    if (vide !== null) sel.appendChild(el("option", {value: "", text: vide}));
    var connu = false;
    items.forEach(function (x) { if (x.v === valeur) connu = true; sel.appendChild(el("option", {value: x.v, text: x.t})); });
    if (valeur && !connu) sel.appendChild(el("option", {value: valeur, text: "(inconnu dans Asker : " + valeur + ")"}));
    sel.value = valeur || "";
  }

  // Ligne « lieux Asker » sous un creneau : site, poste(s) d'entree, lieu de rendez-vous, parking
  function ligneAsker(cr, premier) {
    var r = referentiel;
    var a = cr.asker || {site_id: null, poste_ids: [], lieu_id: null, parking_cle: null};
    var selS = el("select", {"aria-label": "Site Asker"});
    var selP = el("div", {"class": "fa-cr-postes", role: "group", "aria-label": "Postes d'entrée Asker"});
    var selL = el("select", {"aria-label": "Lieu de rendez-vous Asker"});
    var selK = el("select", {"aria-label": "Parking Asker"});
    function lieu() { return (r.lieux || []).filter(function (x) { return x.id === a.lieu_id; })[0]; }
    function remplir() {
      optionsSelect(selS, (r.sites || []).map(function (x) { return {v: x.id, t: x.nom}; }), a.site_id, "Choisir un site...");
      vider(selP);
      var postes = (r.postes || []).filter(function (x) { return x.siteId === a.site_id; });
      var choix = postes.map(function (x) { return {v: x.id, t: x.nom + (x.parDefaut ? " (par défaut)" : "")}; });
      a.poste_ids.forEach(function (id) {
        if (!postes.some(function (x) { return x.id === id; })) choix.push({v: id, t: "(inconnu dans Asker : " + id + ")"});
      });
      if (!choix.length) selP.appendChild(el("span", {"class": "fa-muted", text: a.site_id ? "Aucun poste" : "Choisir d'abord le site"}));
      choix.forEach(function (x) {
        var cb = el("input", {type: "checkbox", value: x.v});
        cb.checked = a.poste_ids.indexOf(x.v) >= 0;
        cb.addEventListener("change", function () {
          a.poste_ids = Array.prototype.filter.call(selP.querySelectorAll("input"), function (c) { return c.checked; })
            .map(function (c) { return c.value; });
          maj();
        });
        selP.appendChild(el("label", {"class": "fa-cr-poste"}, [cb, x.t]));
      });
      optionsSelect(selL, (r.lieux || []).filter(function (x) { return x.siteId === a.site_id; })
        .map(function (x) { return {v: x.id, t: x.nom}; }), a.lieu_id, "Aucun lieu de rendez-vous");
      var l = lieu();
      optionsSelect(selK, ((l && l.parkings) || []).map(function (x) { return {v: x.cle, t: x.nom}; }), a.parking_cle, "Aucun parking");
    }
    function maj() { cr.asker = a; }
    selS.addEventListener("change", function () {
      a.site_id = selS.value || null;
      var postes = (r.postes || []).filter(function (x) { return x.siteId === a.site_id; });
      a.poste_ids = postes.filter(function (x) { return x.parDefaut; }).map(function (x) { return x.id; });
      a.lieu_id = null; a.parking_cle = null;
      maj(); remplir();
    });
    selL.addEventListener("change", function () {
      a.lieu_id = selL.value || null;
      var l = lieu();
      a.parking_cle = l && l.parkingParDefaut ? l.parkingParDefaut : null;
      maj(); remplir();
    });
    selK.addEventListener("change", function () { a.parking_cle = selK.value || null; maj(); });
    remplir();
    // un seul bouton de recopie, sur le premier creneau (le meme sur chaque ligne alourdissait tout)
    var tous = premier && creneauxEdit.length > 1 ? el("button", {"class": "fa-btn fa-btn-sm", type: "button",
      title: "Recopier le site, les postes, le lieu et le parking de ce créneau sur tous les autres", onclick: function () {
      creneauxEdit.forEach(function (x) { x.asker = copieAsker(a); });
      dessinerCreneaux();
      toast("success", "Lieux recopiés sur tous les créneaux : enregistrez les créneaux.");
    }}, [icone("content_copy"), "Recopier sur tous"]) : null;
    return el("tr", {"class": "fa-cr-asker"}, [el("td", {colspan: "10"}, [el("div", {"class": "fa-cr-asker-g"}, [
      el("span", {"class": "fa-cr-asker-t"}, [icone("badge"), "Asker"]),
      el("label", null, [el("span", {text: "Site"}), selS]),
      el("div", {"class": "fa-cr-champ"}, [el("span", {text: "Postes"}), selP]),
      el("label", null, [el("span", {text: "Lieu"}), selL]),
      el("label", null, [el("span", {text: "Parking"}), selK]), tous])])]);
  }

  function dessinerCreneaux() {
    var tb = vider($("fa-cr-corps"));
    if (!creneauxEdit.length) {
      tb.appendChild(el("tr", null, [el("td", {"class": "fa-vide", colspan: "10", text: "Aucun créneau. Ajoutez-en un."})]));
    }
    creneauxEdit.forEach(function (cr, i) {
      var lib = el("input", {type: "text", maxlength: "120", value: cr.libelle, placeholder: "samedi 12 décembre 2026 à 9 h 00",
                             "aria-label": "Libellé du créneau"});
      var du = el("input", {type: "date", value: cr.du || "", "aria-label": "Date du créneau"});
      var de = el("input", {type: "time", value: cr.de || "", "aria-label": "Heure de début"});
      var a = el("input", {type: "time", value: cr.a || "", "aria-label": "Heure de fin"});
      du.addEventListener("input", function () { cr.du = du.value; cr.autoDu = false; });
      de.addEventListener("input", function () { cr.de = de.value; cr.autoDe = false; });
      a.addEventListener("input", function () { cr.a = a.value; });
      // Voeu : rien choisi (null) = deduit du libelle, comme sur le serveur (store.voeu_du_libelle)
      var selV = el("select", {"aria-label": "Correspond au vœu"});
      function majVoeux() {
        vider(selV);
        var d = voeuDuLibelle(cr.libelle);
        selV.appendChild(el("option", {value: "", text: d ? VOEUX[d] + " (déduit du libellé)" : "(aucun, rien de déduit du libellé)"}));
        selV.appendChild(el("option", {value: "aucun", text: "(aucun)"}));
        ORDRE_VOEU.slice(0, 5).forEach(function (k) {
          selV.appendChild(el("option", {value: k, text: k === "janvier" ? "Session de janvier" : VOEUX[k]}));
        });
        selV.value = cr.voeu || "";
      }
      majVoeux();
      selV.addEventListener("change", function () { cr.voeu = selV.value || null; });
      lib.addEventListener("input", function () {
        cr.libelle = lib.value;
        majVoeux();
        // date et heure deduites du libelle, seulement dans un champ vide ou deja pre-rempli
        var h = horaireDuLibelle(cr.libelle);
        if (h.du && (!cr.du || cr.autoDu)) { cr.du = h.du; cr.autoDu = true; du.value = h.du; }
        if (h.de && (!cr.de || cr.autoDe)) { cr.de = h.de; cr.autoDe = true; de.value = h.de; }
      });
      var occ = el("td", {"class": "fa-num"});
      function majOcc() {
        occ.textContent = cr.id ? cr.attribues + " / " + (cr.places || "?") : "nouveau";
        occ.className = "fa-num" + (cr.id && cr.places && cr.attribues > cr.places ? " fa-plein" : "");
        occ.title = cr.id && cr.places && cr.attribues > cr.places ? "Plus de candidats que de places" : "";
      }
      var pl = el("input", {type: "number", min: "1", step: "1", value: cr.places ? String(cr.places) : "", "aria-label": "Places"});
      pl.addEventListener("input", function () { cr.places = pl.value === "" ? null : Number(pl.value); majOcc(); });
      majOcc();
      // Reserve : complementaires a appeler en cas de desistement sur ce creneau
      var occR = el("td", {"class": "fa-num"});
      function majOccR() {
        var trop = cr.id && cr.reserve !== null && cr.reserve_attribuee > cr.reserve;
        occR.textContent = cr.id ? cr.reserve_attribuee + " / " + (cr.reserve === null ? "?" : cr.reserve) : "nouveau";
        occR.className = "fa-num" + (trop ? " fa-plein" : "");
        occR.title = trop ? "Plus de complémentaires que de places de réserve" : "";
      }
      var rs = el("input", {type: "number", min: "0", step: "1", value: cr.reserve === null ? "" : String(cr.reserve),
                            "aria-label": "Réserve (liste complémentaire)"});
      rs.addEventListener("input", function () { cr.reserve = rs.value === "" ? null : Number(rs.value); majOccR(); });
      majOccR();
      var utilise = cr.attribues + cr.reserve_attribuee;
      var sup = el("button", {"class": "fa-icon-btn", type: "button", "aria-label": "Supprimer le créneau",
        title: utilise ? "Attribué à " + pluriel(utilise, "candidat") + " : suppression impossible" : "Supprimer",
        disabled: utilise > 0, onclick: function () { creneauxEdit.splice(i, 1); dessinerCreneaux(); }}, [icone("delete")]);
      tb.appendChild(el("tr", {"class": askerActif() ? "fa-cr-main" : null}, [el("td", {"class": "fa-cr-lib"}, [lib]), el("td", {"class": "fa-cr-date"}, [du]),
        el("td", {"class": "fa-cr-heure"}, [de]), el("td", {"class": "fa-cr-heure"}, [a]),
        el("td", {"class": "fa-cr-voeu"}, [selV]),
        el("td", {"class": "fa-cr-places"}, [pl]), occ, el("td", {"class": "fa-cr-places"}, [rs]), occR,
        el("td", null, [sup])]));
      if (askerActif()) tb.appendChild(ligneAsker(cr, i === 0));
    });
  }

  // Meme regle que store.voeu_du_libelle (le serveur fait foi) : janvier ; sinon samedi /
  // dimanche + heure avant 12 h (matin) ou apres (apres-midi), a defaut « matin » / « après-midi ».
  function voeuDuLibelle(lib) {
    var t = " " + (lib || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
      .replace(/[^a-z0-9]+/g, " ").trim() + " ";
    if (t.indexOf(" janvier ") >= 0) return "janvier";
    var sam = t.indexOf(" samedi ") >= 0, dim = t.indexOf(" dimanche ") >= 0;
    if (sam === dim) return null;
    var h = /(?:^|[^0-9])(\d{1,2}) ?h(?: ?\d{2})?(?![a-z0-9])/.exec(t), matin;
    var m = t.indexOf(" matin ") >= 0, am = t.indexOf(" apres midi ") >= 0;
    if (h && Number(h[1]) < 24) matin = Number(h[1]) < 12;
    else if (m !== am) matin = m;
    else return null;
    return (sam ? "sam_" : "dim_") + (matin ? "matin" : "am");
  }

  function ajouterCreneau() {
    creneauxEdit.push({id: null, libelle: "", places: 10, attribues: 0, voeu: null, reserve: 6, reserve_attribuee: 0,
                       du: "", de: "", a: "", asker: null, autoDu: false, autoDe: false});
    dessinerCreneaux();
    var champs = $("fa-cr-corps").querySelectorAll("input[type=text]");
    if (champs.length) champs[champs.length - 1].focus();
  }

  function enregistrerCreneaux() {
    var liste = creneauxEdit.map(function (c) {
      var x = {libelle: (c.libelle || "").trim(), places: c.places, voeu: c.voeu || null, reserve: c.reserve,
               du: c.du || null, de: c.de || null, a: c.a || null, asker: copieAsker(c.asker)};
      if (c.id) x.id = c.id;
      return x;
    });
    if (liste.some(function (c) {
      return !c.libelle || !(c.places >= 1) || Math.floor(c.places) !== c.places ||
        !(c.reserve >= 0) || Math.floor(c.reserve) !== c.reserve;
    })) {
      toast("warning", ERREURS.creneaux_invalides); return;
    }
    if (liste.some(function (c) { return c.de && c.a && !(c.de < c.a); })) {
      toast("warning", ERREURS.horaires_invalides); return;
    }
    $("fa-cr-enregistrer").disabled = true;
    api("PUT", "/reglages", {creneaux: liste}).then(function (d) {
      $("fa-cr-enregistrer").disabled = false;
      if (!d.ok) { toast("error", message(d)); return; }
      chargerCreneaux(d.creneaux || []);
      toast("success", "Créneaux enregistrés.");
      gabarits = null;  // l'apercu de la convocation reprend le premier creneau
    });
  }

  // --- Demarrage ---------------------------------------------------------------------------

  var minuterie = null;
  function sonderEtat() {
    clearInterval(minuterie);
    minuterie = setInterval(function () {
      if (ongletCourant === "campagne" && !document.hidden) chargerEtat();
    }, 3000);
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".fa-tab").forEach(function (b) {
      b.addEventListener("click", function () { ouvrirOnglet(b.getAttribute("data-tab")); });
    });
    $("fa-import").addEventListener("submit", importer);
    $("fa-import-fichier").addEventListener("change", function () {
      var f = this.files[0];
      $("fa-import-nom").textContent = f ? f.name : "Choisir l'export Forms (.xlsx)";
      this.nextElementSibling.classList.toggle("choisi", !!f);
    });
    $("fa-f-statut").addEventListener("change", chargerCandidats);
    $("fa-f-decision").addEventListener("change", chargerCandidats);
    $("fa-f-lp").addEventListener("change", chargerCandidats);
    $("fa-asker-sync").addEventListener("click", function () { synchroniserAsker(null); });
    $("fa-asker-sync-un").addEventListener("click", function () {
      if ($("fa-asker-creneau").value) synchroniserAsker($("fa-asker-creneau").value); });
    $("fa-asker-actualiser").addEventListener("click", actualiserAsker);
    $("fa-disp-go").addEventListener("click", validerDOffice);
    $("fa-ct-form").addEventListener("submit", ajouterCompteTest);
    $("fa-ct-asker").addEventListener("click", synchroniserComptesTest);
    $("fa-ac-form").addEventListener("submit", ajouterCandidat);
    $("fa-rp-apercu").addEventListener("click", apercuRepecher);
    $("fa-rp-appliquer").addEventListener("click", appliquerRepecher);
    document.querySelectorAll('input[name="fa-rp-mode"]').forEach(function (b) { b.addEventListener("change", invaliderRepechage); });
    ["fa-rp-n", "fa-rp-emails"].forEach(function (i) { $(i).addEventListener("input", invaliderRepechage); });
    $("fa-s-apercu").addEventListener("click", apercuSeuils);
    $("fa-s-appliquer").addEventListener("click", appliquerSeuils);
    ["fa-s-initiale", "fa-s-comp"].forEach(function (i) {
      $(i).addEventListener("input", function () { apercuSeuilsFait = null; $("fa-s-appliquer").disabled = true; });
    });
    $("fa-rep-apercu").addEventListener("click", apercuRepartir);
    $("fa-rep-appliquer").addEventListener("click", appliquerRepartir);
    ["fa-rep-ordre", "fa-rep-comp"].forEach(function (i) {
      $(i).addEventListener("change", function () { apercuRepartition = null; $("fa-rep-appliquer").disabled = true; });
    });
    $("fa-f-fictifs").addEventListener("change", chargerCandidats);
    var att = null;
    $("fa-f-q").addEventListener("input", function () { clearTimeout(att); att = setTimeout(chargerCandidats, 250); });
    $("fa-d-fermer").addEventListener("click", fermerDetail);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && $("fa-modal").hidden && !$("fa-detail").hidden) fermerDetail();
    });
    $("fa-g-apercu").addEventListener("click", apercu);
    $("fa-g-enregistrer").addEventListener("click", enregistrerGabarit);
    $("fa-essai").addEventListener("click", essai);
    $("fa-g-objet").addEventListener("input", majBoutonEssai);
    $("fa-g-corps").addEventListener("input", majBoutonEssai);
    $("fa-cible").addEventListener("change", reinitCompte);
    $("fa-g-type").addEventListener("change", changerType);
    $("fa-compter").addEventListener("click", compter);
    $("fa-lancer").addEventListener("click", lancer);
    $("fa-arreter").addEventListener("click", function () {
      actionCampagne("arreter", function () { return "Campagne arrêtée : les e-mails en file restent en file."; }); });
    $("fa-reprendre").addEventListener("click", function () {
      actionCampagne("reprendre", function () { return "Campagne reprise."; }); });
    $("fa-renvoyer").addEventListener("click", renvoyer);
    $("fa-reglages").addEventListener("submit", enregistrerReglages);
    $("fa-cr-ajouter").addEventListener("click", ajouterCreneau);
    $("fa-cr-enregistrer").addEventListener("click", enregistrerCreneaux);
    $("fa-r-candidat").addEventListener("change", function () { choisirCandidat($("fa-r-candidat").value); });
    $("fa-r-tentative").addEventListener("change", function () {
      var x = fiche.essais[Number($("fa-r-tentative").value)];
      if (x) { fiche.t = x.t; afficherFiche(); }
    });
    $("fa-r-detail").addEventListener("click", function () { if (fiche.id) ouvrirDetail(fiche.id); });
    chargerBandeau();
    sonderEtat();
    var h = (location.hash || "").slice(1);
    ouvrirOnglet(["candidats", "campagne", "resultats", "reglages"].indexOf(h) >= 0 ? h : "candidats");
  });
})();
