// ecrans_blocs.js - Rendu detaille des blocs des ecrans personnalises (Tele,
// Ordinateur, et detail d'un bloc).
//
//   EcransBlocs[id](noeud, donnees, contexte)
//     noeud     conteneur du contenu, persistant : le rendu le remplit entierement
//     donnees   celles de la source (formes : ecrans_sources.py)
//     contexte  { type, options, reponse, maintenant (ms, horloge du serveur),
//                 detail (vrai : tout afficher, la fenetre defile) }
//     rend true s'il a lui-meme affiche reponse.mention
//   EcransBlocs.outils : fonctions partagees et testees (tests/js/)
//
// Appele a chaque reponse, a chaque minute et a chaque redimensionnement.
// Inconnu (null) s'ecrit "inconnu", jamais 0. Un etat porte toujours un mot ou
// une icone en plus de sa couleur. Donnees posees par textContent seulement.
(function () {
  "use strict";

  var MIN = 60000;
  var INSECABLE = "\u00a0";

  // ------------------------------------------------------------------
  // Textes (fonctions pures)
  // ------------------------------------------------------------------

  // Heure de Paris quel que soit le fuseau de la machine
  function format(options) {
    return new Intl.DateTimeFormat("fr-FR", Object.assign({ timeZone: "Europe/Paris" }, options));
  }
  var HEURE = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  var JOUR = format({ year: "numeric", month: "2-digit", day: "2-digit" });

  function heure(instant) {
    return instant === null || instant === undefined ? null : HEURE.format(new Date(instant));
  }

  function connu(v) { return v !== null && v !== undefined; }

  // "|| 0" : jamais "-0"
  function nombre(v) { return connu(v) ? (Math.round(v) || 0).toLocaleString("fr-FR") : "inconnu"; }

  function pluriel(n, mot) { return mot + (Math.abs(n) > 1 ? "s" : ""); }

  function duree(minutes) {
    var m = Math.max(0, Math.round(minutes));
    if (m < 60) return m + INSECABLE + "min";
    if (m < 1440) return Math.floor(m / 60) + INSECABLE + "h" + (m % 60 ? INSECABLE + String(m % 60).padStart(2, "0") : "");
    var h = Math.floor((m % 1440) / 60);
    return Math.floor(m / 1440) + INSECABLE + "j" + (h ? INSECABLE + h + INSECABLE + "h" : "");
  }

  function dansCombien(iso, maintenant) {
    var m = Math.ceil((Date.parse(iso) - maintenant) / MIN);
    return m <= 1 ? "maintenant" : "dans " + duree(m);
  }

  function ilYA(iso, maintenant) {
    return "il y a " + duree(Math.floor((maintenant - Date.parse(iso)) / MIN));
  }

  // date : AAAA-MM-JJ, jour de Paris
  function jourRelatif(date, maintenant) {
    var p = JOUR.format(new Date(maintenant)).split("/");      // JJ/MM/AAAA
    var ecart = Math.round((Date.parse(date) - Date.UTC(p[2], p[1] - 1, p[0])) / 86400000);
    if (ecart === 0) return "";
    return ecart === 1 ? "demain" : date.slice(8, 10) + "/" + date.slice(5, 7);
  }

  function horaire(e) { return (e.fermeture ? "fin" + INSECABLE : "") + e.heure; }

  // Le chiffre du mur des intrusions peut etre inferieur au reel
  function aTraiter(n) { return (n > 0 ? "au moins" + INSECABLE : "") + nombre(n); }

  function textePluie(p, maintenant) {
    if (!p) return "Prévision de pluie indisponible";
    if (p.en_cours) return "Pluie en cours, " + (p.fin_a ? "fin vers " + heure(p.fin_a) : "fin inconnue");
    if (!p.attendue) return "Pas de pluie" + (p.horizon_min ? " d'ici " + duree(p.horizon_min) : " prévue");
    if (!p.a) return "Pluie attendue";
    var delai = dansCombien(p.a, maintenant);
    return delai === "maintenant" ? "Pluie imminente (" + heure(p.a) + ")"
      : "Pluie " + delai + " (" + heure(p.a) + ")";
  }

  // Une balise peut appartenir a plusieurs groupes : la compter une fois
  function compterUnites(groupes) {
    var vues = {};
    groupes.forEach(function (g) { g.unites.forEach(function (u) { vues[u.nom] = u; }); });
    var unites = Object.keys(vues).map(function (n) { return vues[n]; });
    return { total: unites.length,
      en_ligne: unites.filter(function (u) { return u.en_ligne; }).length,
      engagees: unites.filter(function (u) { return ["engagee", "sur_place", "fin"].indexOf(u.activite) >= 0; }).length };
  }

  // Terrains a jour d'abord ; `rempli` : le plus rempli d'entre eux, ou null.
  // L'ordre recu (taux decroissant, inconnus a la fin) est garde.
  function classerTerrains(terrains, limite_s, maintenant) {
    var tous = terrains.map(function (t) {
      return Object.assign({}, t, { perime: t.perime ||
        Boolean(t.releve_a && limite_s && maintenant - Date.parse(t.releve_a) > limite_s * 1000) });
    });
    var frais = tous.filter(function (t) { return !t.perime; });
    return { rempli: frais.filter(function (t) { return connu(t.taux); })[0] || null,
      terrains: frais.concat(tous.filter(function (t) { return t.perime; })) };
  }

  // ------------------------------------------------------------------
  // Elements
  // ------------------------------------------------------------------

  // el("div", "classe", enfant, ...) : noeud ou texte ; null ignore
  function el(tag, classe) {
    var n = document.createElement(tag);
    if (classe) n.className = classe;
    for (var i = 2; i < arguments.length; i++) {
      if (connu(arguments[i])) n.append(arguments[i]);
    }
    return n;
  }

  function icone(nom, classe) {
    var n = el("span", "material-symbols-outlined" + (classe ? " " + classe : ""), nom);
    n.setAttribute("aria-hidden", "true");
    return n;
  }

  // Valeur : barree par la feuille de style quand elle est perimee
  function valeur(texte) {
    return el("span", texte === "inconnu" ? "ecb-inconnu" : "ecb-v", texte);
  }

  // Niveaux de Cockpit -> teinte, toujours doublee d'une icone et d'un mot
  var TEINTES = {
    ok: "check_circle", vigilance: "visibility", danger: "warning", critique: "crisis_alert",
    neutre: "radio_button_unchecked"
  };
  function pastille(teinte, texte) {
    return el("span", "ecb-pastille ecb-t-" + teinte, icone(TEINTES[teinte]), el("span", "", texte));
  }

  // Chiffre principal : valeur, unite, puis libelle et etat a cote
  function vedette(texte, unite) {
    var n = el("div", "ecb-vedette", el("span", "ecb-chiffre", valeur(texte),
      unite && texte !== "inconnu" ? el("small", "", unite) : null));
    var cote = el("div", "ecb-cote");
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) cote.append(arguments[i]);
    n.append(cote);
    return n;
  }

  function jauge(part, teinte) {
    var barre = el("span", "ecb-t-" + teinte);
    barre.style.width = Math.max(0, Math.min(100, part)) + "%";
    return el("div", "ecb-jauge", barre);
  }

  // Trois colonnes : repere, texte (et sous-texte), valeur a droite
  function ligne(gauche, texte, sous, droite) {
    return el("li", "ecb-ligne", el("span", "ecb-gauche", gauche),
      el("span", "ecb-texte", el("b", "", texte), sous ? el("span", "ecb-sous", sous) : null),
      el("span", "ecb-droite", droite));
  }

  function message(texte, nomIcone) {
    return el("div", "ecb-message", nomIcone ? icone(nomIcone) : null, el("p", "", texte));
  }

  // Remplit le noeud : tete (vedette et resumes), puis liste. La liste garde ce
  // qui tient dans sa hauteur et compte le reste ; `omis` : deja ecartes par le
  // serveur.
  function poser(noeud, contexte, tete, lignes, omis) {
    noeud.replaceChildren();
    if (tete.length) {
      var t = el("div", "ecb-tete");
      tete.forEach(function (n) { if (n) t.append(n); });
      noeud.append(t);
    }
    if (!lignes || !lignes.length) return;
    var liste = el("ul", "ecb-liste");
    lignes.forEach(function (l) { liste.append(l); });
    noeud.append(liste);
    var reste = el("li", "ecb-reste");
    function compter(n) { reste.textContent = "et " + n + (n > 1 ? " autres" : " autre"); }
    omis = omis || 0;
    if (omis) { compter(omis); liste.append(reste); }
    if (contexte.detail) return;
    function deborde() {
      var d = liste.lastElementChild;
      return d.offsetTop + d.offsetHeight > liste.clientHeight + 1;
    }
    for (var i = lignes.length - 1; i >= 0 && deborde(); i--) {
      lignes[i].remove();
      compter(++omis);
      liste.append(reste);
    }
    // Aucune ligne entiere : la tete dit l'essentiel, "autres" n'aurait pas de sens
    if (liste.firstElementChild === reste) liste.remove();
  }

  // Source sans donnees pour l'evenement : sa mention dit pourquoi
  function sansDonnees(noeud, contexte) {
    noeud.replaceChildren(message(contexte.reponse.mention || "aucune donnée", "do_not_disturb_on"));
    return true;
  }

  // ------------------------------------------------------------------
  // Blocs
  // ------------------------------------------------------------------

  var CIELS = {
    "clair": ["clear_day", "Ciel clair", "clear_night"],
    "peu-nuageux": ["partly_cloudy_day", "Peu nuageux", "partly_cloudy_night"],
    "nuageux": ["cloud", "Nuageux"], "couvert": ["cloud", "Couvert"],
    "brouillard": ["foggy", "Brouillard"], "bruine": ["rainy_light", "Bruine"],
    "pluie": ["rainy", "Pluie"], "neige": ["weather_snowy", "Neige"],
    "averses": ["rainy", "Averses"], "orage": ["thunderstorm", "Orage"]
  };
  var VIGILANCES = { vert: "ok", jaune: "vigilance", orange: "danger", rouge: "critique" };

  function vigilanceMeteo(v) {
    if (!v) return pastille("neutre", "Vigilance inconnue");
    var ordre = Object.keys(VIGILANCES);
    var jour = v.couleur_jour || v.couleur_max;
    var n = el("div", "ecb-groupe", pastille(VIGILANCES[jour] || "neutre", "Vigilance " + (jour === "vert" ? "verte" : jour || "inconnue") +
      ((v.phenomenes_jour || []).length ? " : " + v.phenomenes_jour.join(", ") : "")));
    // Le pire a venir est annonce a part : il ne qualifie pas l'instant present
    if (ordre.indexOf(v.couleur_max) > ordre.indexOf(jour)) {
      var nouveaux = (v.phenomenes_max || []).filter(function (p) { return (v.phenomenes_jour || []).indexOf(p) < 0; });
      n.append(pastille(VIGILANCES[v.couleur_max], "puis " + v.couleur_max +
        (nouveaux.length ? " : " + nouveaux.join(", ") : "")));
    }
    if (v.perime !== false) n.append(el("span", "ecb-note", v.perime ? "bulletin périmé" : "âge du bulletin inconnu"));
    else if (v.retard_collecte) n.append(el("span", "ecb-note", "bulletin non rafraîchi"));
    return n;
  }

  function meteo(noeud, d, c) {
    var ciel = CIELS[d.picto];
    poser(noeud, c, [
      vedette(nombre(d.temperature_c), "°C",
        ciel ? icone(d.jour === false && ciel[2] || ciel[0], "ecb-ciel") : null,
        el("span", "", ciel ? ciel[1] : "Ciel inconnu")),
      vigilanceMeteo(d.vigilance)]);
  }

  function pluie_vent(noeud, d, c) {
    var r = d.rafale_kmh;
    var rang = d.seuils.filter(function (s) { return r >= s; }).length;
    var niveau = ["ok", "vigilance", "danger", "critique"][rang];
    var vent = el("div", "ecb-fait");
    if (connu(d.direction_deg)) {
      var fleche = icone("navigation");                 // pointe vers ou va le vent
      fleche.style.transform = "rotate(" + (d.direction_deg + 180) + "deg)";
      vent.append(fleche);
    }
    vent.append(el("span", "", "Vent ", valeur(connu(d.vent_kmh) ? nombre(d.vent_kmh) + INSECABLE + "km/h" : "inconnu"),
      d.direction ? ", " + d.direction : ""));
    var tete = [vedette(nombre(r), "km/h", el("span", "", "Rafale"),
      connu(r) ? pastille(niveau, ["Normal", "Vigilance", "Danger", "Critique"][rang]) : null)];
    if (connu(r)) {
      var j = jauge(r, niveau);                         // 0 a 100 km/h, butee au-dela
      d.seuils.forEach(function (s) {
        var repere = el("i", "");
        repere.style.left = s + "%";
        j.append(repere);
      });
      tete.push(j);
    }
    var p = d.prochaine_pluie;
    tete.push(vent, el("div", "ecb-fait", icone(!p ? "help" : p.en_cours || p.attendue ? "rainy" : "umbrella"),
      el("span", p ? "ecb-v" : "ecb-inconnu", textePluie(p, c.maintenant) +
        (p && connu(p.intensite_mmh) && (p.en_cours || p.attendue)
          ? ", " + p.intensite_mmh.toLocaleString("fr-FR") + INSECABLE + "mm/h" : ""))));
    poser(noeud, c, tete);
  }

  var ALERTES = { critique: "critique", danger: "danger", vigilance: "vigilance", info: "neutre" };
  var PORTES = {
    normal: ["ok", "Normal"], vigilance: ["vigilance", "Vigilance"],
    saturation_prevue: ["danger", "Saturation prévue"], saturation: ["critique", "Saturation"]
  };
  var MODES = { entree: "Entrée", sortie: "Sortie", mixte: "Mixte" };

  function portes(noeud, d, c) {
    if (!d.direct || !d.totaux) return sansDonnees(noeud, c);
    var graves = (d.alertes || []).filter(function (a) { return a.niveau !== "info"; });
    var pire = Object.keys(ALERTES).filter(function (n) {
      return graves.some(function (a) { return a.niveau === n; });
    })[0];
    var lignes = (d.alertes || []).map(function (a) {
      var t = ALERTES[a.niveau] || "neutre";
      return ligne(icone(TEINTES[t], "ecb-t-" + t), a.porte, a.texte, valeur(a.quand));
    }).concat((d.portes || []).map(function (p) {
      var n = PORTES[p.niveau] || ["neutre", "Niveau inconnu"];
      if (p.fermee) return ligne(icone("lock"), p.porte, "Fermée", "");
      return ligne(icone(TEINTES[n[0]], "ecb-t-" + n[0]), p.porte, (MODES[p.mode] || "Sens inconnu") + ", " +
        (connu(p.charge) ? n[1].toLowerCase() + ", " + Math.round(p.charge * 100) + INSECABLE + "% de la capacité" : "charge inconnue"),
        valeur(connu(p.debit.entree) && connu(p.debit.sortie)
          ? nombre(p.debit.entree + p.debit.sortie) + "/h" : "inconnu"));
    }));
    poser(noeud, c, [
      vedette(nombre(d.alertes ? graves.length : null), null, el("span", "", pluriel(graves.length, "alerte")),
        !d.alertes ? null : pire ? pastille(pire, pire.charAt(0).toUpperCase() + pire.slice(1)) : pastille("ok", "Rien à signaler")),
      el("div", "ecb-comptes", el("span", "", "Entrée ", valeur(connu(d.totaux.debit_entree) ? nombre(d.totaux.debit_entree) + "/h" : "inconnu")),
        el("span", "", "Sortie ", valeur(connu(d.totaux.debit_sortie) ? nombre(d.totaux.debit_sortie) + "/h" : "inconnu")))], lignes);
  }

  function presents(noeud, d, c) {
    if (!d.direct) return sansDonnees(noeud, c);
    var tete = [vedette(nombre(d.valeur), null, el("span", "", "présents sur site"))];
    if (connu(d.valeur) && d.maximum > 0) {
      var part = d.valeur / d.maximum * 100;
      tete.push(jauge(part, "neutre"), el("div", "", valeur(Math.round(part) + INSECABLE + "%"),
        " du maximum de " + nombre(d.maximum)));
    }
    poser(noeud, c, tete);
  }

  var REMPLISSAGES = { normal: ["ok", "Normal"], vigilance: ["vigilance", "Vigilance"], critique: ["critique", "Critique"] };

  function parkings(noeud, d, c) {
    if (!d.direct || !d.terrains.length) return sansDonnees(noeud, c);
    var classes = classerTerrains(d.terrains, c.reponse.limite_s, c.maintenant);
    function taux(t) { return connu(t.taux) ? nombre(t.taux) + INSECABLE + "%" : "inconnu"; }
    function places(t) {
      return (connu(t.occupe) ? nombre(t.occupe) : "occupation inconnue") +
        (connu(t.capacite) ? " sur " + nombre(t.capacite) : "");
    }
    var lignes = classes.terrains.map(function (t) {
      var n = REMPLISSAGES[t.niveau] || ["neutre", ""];
      var l = ligne(icone(t.type === "camping" ? "camping" : "local_parking"), t.nom,
        t.perime ? (t.releve_a ? "périmé, relevé de " + heure(t.releve_a) : "aucun relevé")
          : t.type + ", " + places(t),
        el("span", "ecb-taux", n[1] && !t.perime ? icone(TEINTES[n[0]], "ecb-t-" + n[0]) : null, valeur(taux(t))));
      if (t.perime) l.classList.add("ecb-perimee");
      return l;
    });
    var r = classes.rempli;
    var niveau = r && REMPLISSAGES[r.niveau];
    poser(noeud, c, [r
      ? vedette(nombre(r.taux), "%", el("span", "", r.nom + ", " + r.type), niveau ? pastille(niveau[0], niveau[1]) : null)
      : el("div", "ecb-fait ecb-inconnu", icone("help"), "Aucun taux à jour"),
      r ? el("div", "ecb-secondaire", places(r)) : null],
    r ? lignes.filter(function (l, i) { return classes.terrains[i] !== r; }) : lignes);
  }

  // Mots et severites du mur trafic (templates/circulation.html)
  var AXES = [["ok", "Fluide"], ["ok", "Dense"], ["vigilance", "Ralenti"], ["danger", "Fort ralenti"], ["critique", "Bouchon"]];
  var VERDICTS = [["ok", "Fluide"], ["vigilance", "Vigilance"], ["danger", "Tension"], ["critique", "Critique"]];

  function temps_acces(noeud, d, c) {
    if (!d.terrains.length) {
      noeud.replaceChildren(message("Aucun temps d'accès relevé", "do_not_disturb_on"));
      return;
    }
    function minutes(s) { return Math.round(s / 60); }
    function retard(t) {
      if (!connu(t.deltaSeconds)) return "inconnu";
      var m = minutes(t.deltaSeconds);
      return (m > 0 ? "+" : "") + nombre(m);
    }
    function sens(t) { return { in: "entrée", out: "sortie" }[t.direction] || "sens inconnu"; }
    function trajet(t) { return connu(t.currentTime) ? duree(minutes(t.currentTime)) + " de trajet" : "trajet inconnu"; }
    var pire = d.terrains[0];
    var lignes = d.terrains.slice(1).map(function (t) {
      var s = AXES[t.severity];
      var r = retard(t);
      return ligne(icone(TEINTES[s[0]], "ecb-t-" + s[0]), t.terrain + ", " + sens(t), s[1] + ", " + trajet(t),
        valeur(r === "inconnu" ? r : r + INSECABLE + "min"));
    });
    var a = AXES[pire.severity];
    poser(noeud, c, [vedette(retard(pire), "min", el("span", "", pire.terrain + ", " + sens(pire)), pastille(a[0], a[1])),
      el("div", "ecb-fait", trajet(pire) + (pire.historicTime ? ", " + duree(minutes(pire.historicTime)) + " d'habitude"
        : ", sans temps habituel"))], lignes);
  }

  function trafic(noeud, d, c) {
    var v = VERDICTS[d.verdict] || ["neutre", "inconnu"];
    var n = d.comptes;
    function compte(v, mot) { return el("span", "ecb-compte" + (v ? "" : " ecb-nul"), valeur(nombre(v)), " " + pluriel(v, mot)); }
    poser(noeud, c, [
      el("div", "ecb-verdict ecb-t-" + v[0], icone(TEINTES[v[0]]), valeur(v[1])),
      el("div", "ecb-comptes", compte(n.ACCIDENT, "accident"), compte(n.JAM, "bouchon"), compte(n.HAZARD, "danger"))],
    d.accidents.map(function (a) {
      return ligne(icone("car_crash", "ecb-t-critique"), a.rue || "Rue inconnue", a.ville || "Ville inconnue",
        a.signale_a ? heure(a.signale_a) : "heure inconnue");
    }));
  }

  // Codes de la main courante ecrits sans accents
  var CATEGORIES = { Securite: "Sécurité", Surete: "Sûreté", Fourriere: "Fourrière", MainCourante: "Main courante" };
  var URGENCES = [["EU", "critique"], ["UA", "danger"], ["UR", "vigilance"], ["IMP", "neutre"]];

  function fiches(noeud, d, c) {
    if (!connu(d.total)) return sansDonnees(noeud, c);
    var niveaux = el("div", "ecb-comptes");
    URGENCES.concat(c.detail ? [["aucune", "neutre"]] : []).forEach(function (u) {
      var n = d.urgences[u[0]];
      niveaux.append(el("span", "ecb-compte" + (n ? " ecb-t-" + u[1] : " ecb-nul"),
        el("b", "", u[0] === "aucune" ? "Sans urgence" : u[0]), " ", valeur(nombre(n))));
    });
    poser(noeud, c, [
      vedette(nombre(d.total), null, el("span", "", pluriel(d.total, "fiche") + " " + pluriel(d.total, "ouverte")),
        d.plus_anciennes > 0 ? el("span", "ecb-note", "hors " + nombre(d.plus_anciennes) + " de plus de 30 jours") : null),
      niveaux],
    d.fiches.map(function (f) {
      var u = URGENCES.filter(function (x) { return x[0] === f.urgence; })[0];
      var categorie = (f.categorie || "").replace(/^PC[OS]\./, "");
      return ligne(u ? el("b", "ecb-urgence ecb-t-" + u[1], u[0]) : el("span", "ecb-nul", "-"),
        f.texte || "Sans texte", [f.zone, CATEGORIES[categorie] || categorie].filter(Boolean).join(", "),
        f.ouverte_a ? (c.maintenant - Date.parse(f.ouverte_a) < 1440 * MIN ? heure(f.ouverte_a)
          : ilYA(f.ouverte_a, c.maintenant)) : "heure inconnue");
    }), Math.max(0, d.total - d.fiches.length));
  }

  function intrusions(noeud, d, c) {
    var t = d.totaux;
    poser(noeud, c, [
      vedette(nombre(d.en_cours), null, pastille(d.en_cours > 0 ? "critique" : "ok", "en cours"),
        el("span", "ecb-pastille" + (d.a_traiter > 0 ? " ecb-t-vigilance" : ""), icone("pending_actions"),
          el("span", "", valeur(aTraiter(d.a_traiter)), " à traiter"))),
      el("div", "ecb-fait ecb-secondaire", "Depuis minuit : " + nombre(t.intrusions) + " (" + nombre(t.human) + " " +
        pluriel(t.human, "piéton") + ", " + nombre(t.vehicle) + " " + pluriel(t.vehicle, "véhicule") + ")")],
    d.liste.map(function (i) {
      var cours = i.statut === "en_cours";
      return ligne(icone(cours ? "crisis_alert" : "pending_actions", "ecb-t-" + (cours ? "critique" : "vigilance")),
        i.camera, (cours ? "En cours" : "À traiter") + ", " + (i.nature || "nature inconnue"),
        i.debut ? heure(i.debut) : "heure inconnue");
    }));
  }

  function timeline(noeud, d, c) {
    if (!d.elements) return sansDonnees(noeud, c);
    // Un evenement passe depuis la derniere reponse n'est plus "prochain"
    var minute = Math.floor(c.maintenant / MIN) * MIN;
    var suivants = d.elements.filter(function (e) { return Date.parse(e.debut) >= minute; });
    if (!suivants.length) {
      noeud.replaceChildren(message("Rien à venir", "event_available"));
      return;
    }
    function quand(e) { return [jourRelatif(e.date, c.maintenant), horaire(e)].filter(Boolean).join(" "); }
    function ou(e) { return [e.lieu, e.fin ? "jusqu'à " + e.fin : ""].filter(Boolean).join(", "); }
    var p = suivants[0];
    var delai = dansCombien(p.debut, c.maintenant);
    poser(noeud, c, [
      el("div", "ecb-prochain", el("span", "ecb-delai", valeur(delai)), el("span", "ecb-quand", quand(p))),
      el("div", "ecb-titre-evenement", p.titre || "Sans titre"),
      ou(p) ? el("div", "ecb-fait ecb-secondaire", ou(p)) : null],
    suivants.slice(1).map(function (e) { return ligne(quand(e), e.titre || "Sans titre", ou(e), ""); }));
  }

  var ACTIVITES = { libre: "Libre", engagee: "Engagée", sur_place: "Sur place", pause: "Pause", fin: "Fin d'intervention" };

  function balises(noeud, d, c) {
    if (!d.groupes || !d.groupes.length) return sansDonnees(noeud, c);
    var lignes = [];
    d.groupes.forEach(function (g) {
      var repere = icone(g.icone || "my_location");
      // Couleur choisie par l'exploitant pour ce groupe : une identite, pas un etat
      if (/^#[0-9a-f]{3,8}$/i.test(g.couleur || "")) repere.style.setProperty("--groupe", g.couleur);
      repere.classList.add("ecb-groupe-icone");
      lignes.push(ligne(repere, g.nom, g.engagees + " " + pluriel(g.engagees, "engagée") + ", " + g.libres + " " +
        pluriel(g.libres, "libre"), valeur(g.en_ligne + " / " + g.total)));
      if (c.detail) g.unites.forEach(function (u) {
        var l = ligne("", u.nom, ACTIVITES[u.activite] || "Activité inconnue", u.en_ligne ? "en ligne" : "hors ligne");
        l.classList.add("ecb-unite");
        lignes.push(l);
      });
    });
    var n = compterUnites(d.groupes);
    poser(noeud, c, [vedette(nombre(n.en_ligne), "/ " + nombre(n.total), el("span", "", "en ligne"),
      el("span", "", n.engagees + " " + pluriel(n.engagees, "engagée")))], lignes);
  }

  // radar : fourni par ecrans_radar.js
  var EcransBlocs = {
    meteo: meteo, pluie_vent: pluie_vent, portes: portes, presents: presents, parkings: parkings,
    temps_acces: temps_acces, trafic: trafic, fiches: fiches, intrusions: intrusions,
    timeline: timeline, balises: balises,
    outils: {
      heure: heure, nombre: nombre, duree: duree, dansCombien: dansCombien, ilYA: ilYA,
      jourRelatif: jourRelatif, horaire: horaire, aTraiter: aTraiter, textePluie: textePluie,
      classerTerrains: classerTerrains, compterUnites: compterUnites, el: el, icone: icone, message: message
    }
  };

  if (typeof module === "object" && module.exports) module.exports = EcransBlocs;
  else window.EcransBlocs = EcransBlocs;
})();
