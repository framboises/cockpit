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
// Inconnu (null) s'ecrit "inconnu", jamais 0, et ne donne jamais un etat sain :
// teinte neutre et mot qui le dit. Un etat porte toujours un mot ou une icone en
// plus de sa couleur. Donnees posees par textContent seulement.
// Perime : tout ce qui est mesure (chiffre, heure, niveau) passe par valeur() et
// sort barre ; noms, libelles et reperes fixes (capacite, maximum) restent nets.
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

  // Un evenement passe depuis la derniere reponse n'est plus "prochain"
  function evenementsAVenir(elements, maintenant) {
    var minute = Math.floor(maintenant / MIN) * MIN;
    return elements.filter(function (e) { return Date.parse(e.debut) >= minute; });
  }

  function horaire(e) { return (e.fermeture ? "fin" + INSECABLE : "") + e.heure; }

  function quandEvenement(e, maintenant) {
    return [jourRelatif(e.date, maintenant), horaire(e)].filter(Boolean).join(" ");
  }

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

  // Une balise peut appartenir a plusieurs groupes : la compter une fois.
  // `ref` et non le nom : deux balises peuvent etre homonymes.
  function compterUnites(groupes) {
    var vues = {};
    groupes.forEach(function (g) { g.unites.forEach(function (u) { vues[u.ref] = u; }); });
    var unites = Object.keys(vues).map(function (n) { return vues[n]; });
    return { total: unites.length,
      en_ligne: unites.filter(function (u) { return u.en_ligne; }).length,
      engagees: unites.filter(function (u) { return ["engagee", "sur_place", "fin"].indexOf(u.activite) >= 0; }).length,
      inconnues: unites.filter(function (u) { return !u.activite; }).length };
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

  // Fin d'une liste coupee : [avant, nombre, apres], ou [texte] sans nombre.
  // genre : "minimum" (borne basse) ou "inconnu"
  function texteReste(n, genre) {
    if (genre === "inconnu") return ["et d'autres"];
    return ["et " + (genre === "minimum" ? "au moins " : ""), String(n), n > 1 ? " autres" : " autre"];
  }

  // Le serveur plafonne la liste, pas les deux comptes
  function intrusionsOmises(d) {
    return Math.max(0, (d.en_cours || 0) + (d.a_traiter || 0) - d.liste.length);
  }

  // ------------------------------------------------------------------
  // Etats (fonctions pures) : [teinte, mot], ou null s'il n'y a rien a dire.
  // Teinte "neutre" : etat inconnu.
  // ------------------------------------------------------------------

  var ALERTES = { critique: "Critique", danger: "Danger", vigilance: "Vigilance" };
  var PORTES = {
    normal: ["ok", "Normal"], vigilance: ["vigilance", "Vigilance"],
    saturation_prevue: ["danger", "Saturation prévue"], saturation: ["critique", "Saturation"]
  };
  var REMPLISSAGES = { normal: ["ok", "Normal"], vigilance: ["vigilance", "Vigilance"], critique: ["critique", "Critique"] };
  // Mots et severites du mur trafic (templates/circulation.html)
  var AXES = [["ok", "Fluide"], ["ok", "Dense"], ["vigilance", "Ralenti"], ["danger", "Fort ralenti"], ["critique", "Bouchon"]];
  var VERDICTS = [["ok", "Fluide"], ["vigilance", "Vigilance"], ["danger", "Tension"], ["critique", "Critique"]];
  var VIGILANCES = { vert: "ok", jaune: "vigilance", orange: "danger", rouge: "critique" };

  // Une charge inconnue laisse le serveur a "normal" ; un vrai niveau d'alerte reste
  function etatPorte(p) {
    if (!connu(p.charge) && p.niveau === "normal") return ["neutre", "Charge inconnue"];
    return PORTES[p.niveau] || ["neutre", "Niveau inconnu"];
  }

  function bilanPortes(alertes, portes) {
    if (!alertes) return null;
    var pire = Object.keys(ALERTES).filter(function (n) {
      return alertes.some(function (a) { return a.niveau === n; });
    })[0];
    if (pire) return [pire, ALERTES[pire]];
    var ouvertes = (portes || []).filter(function (p) { return !p.fermee; });
    if (!ouvertes.length) return ["neutre", "Aucune porte ouverte"];
    var n = ouvertes.filter(function (p) { return etatPorte(p)[0] === "neutre"; }).length;
    return n ? ["neutre", n + " " + pluriel(n, "charge") + " " + pluriel(n, "inconnue")] : ["ok", "Rien à signaler"];
  }

  function etatRafale(rafale, seuils) {
    if (!connu(rafale)) return null;
    return [["ok", "Normal"], ["vigilance", "Vigilance"], ["danger", "Danger"], ["critique", "Critique"]][
      seuils.filter(function (s) { return rafale >= s; }).length];
  }

  function etatRemplissage(t) { return connu(t.taux) && REMPLISSAGES[t.niveau] || null; }

  // surveillance : { actives, total } cameras, comme le mur des intrusions
  function surveille(s) { return Boolean(s && connu(s.total) && s.actives > 0); }

  function texteSurveillance(s) {
    if (!s || !connu(s.actives) || !connu(s.total)) return "Surveillance inconnue";
    if (!s.total) return "Aucune caméra surveillée";
    if (!s.actives) return "Surveillance en pause";
    return nombre(s.actives) + " " + pluriel(s.actives, "caméra") + " sur " + nombre(s.total) + " sous surveillance";
  }

  // Une intrusion en cours l'emporte sur un inconnu, une intrusion a traiter sur
  // une surveillance en pause. Sans camera active, "rien" ne veut rien dire
  function bilanIntrusions(enCours, attente, surveillance) {
    if (enCours > 0) return ["critique", "En cours"];
    if (!connu(enCours)) return ["neutre", "En cours : inconnu"];
    if (!connu(attente)) return ["neutre", "À traiter : inconnu"];
    if (attente > 0) return ["vigilance", "À traiter"];
    return surveille(surveillance) ? ["ok", "Rien à signaler"] : ["neutre", texteSurveillance(surveillance)];
  }

  // La severite vaut 0 sans temps habituel ; un trajet de 0 s est un temps absent
  function etatAxe(t) {
    if (!(t.currentTime > 0)) return ["neutre", "Temps inconnu"];
    var etat = connu(t.deltaSeconds) && AXES[t.severity] || ["neutre", "Sans référence"];
    // Un troncon sans mesure peut cacher un bouchon : jamais vert. Un ralentissement
    // mesure ailleurs reste vrai
    return t.partiel && etat[0] === "ok" ? ["neutre", "Mesure partielle"] : etat;
  }

  // Pire d'abord (ordre recu), les axes sans etat a la fin
  function classerAxes(terrains) {
    function evalue(t) { return etatAxe(t)[0] !== "neutre"; }
    return terrains.filter(evalue).concat(terrains.filter(function (t) { return !evalue(t); }));
  }

  function sensAxe(t) { return { in: "entrée", out: "sortie" }[t.direction] || "sens inconnu"; }

  function retardAxe(t) {
    if (!(t.currentTime > 0) || !connu(t.deltaSeconds)) return "inconnu";
    var m = Math.round(t.deltaSeconds / 60);
    return (m > 0 ? "+" : "") + nombre(m);
  }

  // Le verdict vient des accidents et des axes suivis, pas des bouchons Waze
  function etatTrafic(d) {
    var v = VERDICTS[d.verdict] || ["neutre", "Inconnu"];
    var sans = d.axes.suivis - d.axes.evalues;
    if (d.verdict === 0 && !d.axes.evalues) {
      return { teinte: "neutre", mot: "Sans référence", note: "aucun axe évaluable" };
    }
    return { teinte: v[0], mot: v[1], note: d.verdict > 0 && d.comptes.ACCIDENT === 0 ? "retards sur les axes"
      : d.verdict === 0 && sans > 0 ? sans + " " + pluriel(sans, "axe") + " sur " + d.axes.suivis + " sans référence" : "" };
  }

  // niveaux : [teinte, libelle, valeur]. Le pire a venir est annonce a part : il
  // ne qualifie pas l'instant present, meme si le niveau du jour manque.
  function vigilance(v) {
    if (!v) return { niveaux: [["neutre", "Vigilance", "inconnue"]], note: "" };
    var ordre = Object.keys(VIGILANCES);
    var jour = v.couleur_jour;
    var phenomenes = v.phenomenes_jour || [];
    function niveau(couleur, noms) {
      return (couleur === "vert" ? "verte" : couleur) + (noms.length ? " : " + noms.join(", ") : "");
    }
    var teinte = VIGILANCES[jour] || "neutre";
    // Un bulletin perime, sans age ou plus rafraichi ne rassure pas ; son alerte,
    // elle, reste
    if (teinte === "ok" && (v.perime !== false || v.retard_collecte)) teinte = "neutre";
    var niveaux = [VIGILANCES[jour] ? [teinte, "Vigilance", niveau(jour, phenomenes)]
      : ["neutre", "Vigilance du jour", "inconnue"]];
    if (ordre.indexOf(v.couleur_max) > Math.max(0, ordre.indexOf(jour))) {
      niveaux.push([VIGILANCES[v.couleur_max], "puis", niveau(v.couleur_max, (v.phenomenes_max || [])
        .filter(function (p) { return phenomenes.indexOf(p) < 0; }))]);
    }
    return { niveaux: niveaux, note: v.perime ? "bulletin périmé" : v.perime !== false ? "âge du bulletin inconnu"
      : v.retard_collecte ? "bulletin non rafraîchi" : "" };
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

  // Valeur mesuree : barree par la feuille de style quand elle est perimee
  function valeur(texte) {
    return el("span", texte === "inconnu" ? "ecb-inconnu" : "ecb-v", texte);
  }

  // Niveaux de Cockpit -> teinte, toujours doublee d'une icone et d'un mot
  var TEINTES = {
    ok: "check_circle", vigilance: "visibility", danger: "warning", critique: "crisis_alert",
    neutre: "radio_button_unchecked"
  };
  // etat : [teinte, mot]. Un etat inconnu n'est pas une mesure : jamais barre
  function mot(etat) { return el("span", etat[0] === "neutre" ? "" : "ecb-v", etat[1]); }

  function pastille(etat, libelle) {
    return el("span", "ecb-pastille ecb-t-" + etat[0], icone(TEINTES[etat[0]]),
      el("span", "", libelle ? libelle + " " : null, mot(etat)));
  }

  // Texte ou n'est barre que ce qui est mesure
  function phrase() { return el.apply(null, ["span", ""].concat(Array.prototype.slice.call(arguments))); }

  function heureOu(iso, inconnue) { return iso ? valeur(heure(iso)) : inconnue; }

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
  // serveur ; `genre` : voir texteReste.
  function poser(noeud, contexte, tete, lignes, omis, genre) {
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
    function compter(n) {
      var t = texteReste(n, genre);
      reste.replaceChildren(t[0]);
      if (t.length > 1) reste.append(valeur(t[1]), t[2]);
    }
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
  // [icone, mot], ou null si le ciel est inconnu
  function ciel(picto, jour) {
    var c = CIELS[picto];
    return c ? [jour === false && c[2] || c[0], c[1]] : null;
  }

  function vigilanceMeteo(v) {
    var lue = vigilance(v);
    var n = el("div", "ecb-groupe");
    lue.niveaux.forEach(function (x) { n.append(pastille([x[0], x[2]], x[1])); });
    if (lue.note) n.append(el("span", "ecb-note", lue.note));
    return n;
  }

  function meteo(noeud, d, c) {
    var lu = ciel(d.picto, d.jour);
    poser(noeud, c, [
      vedette(nombre(d.temperature_c), "°C",
        lu ? icone(lu[0], "ecb-ciel") : null,
        el("span", "", lu ? valeur(lu[1]) : "Ciel inconnu")),
      vigilanceMeteo(d.vigilance)]);
  }

  function pluie_vent(noeud, d, c) {
    var r = d.rafale_kmh;
    var niveau = etatRafale(r, d.seuils);
    var vent = el("div", "ecb-fait");
    if (connu(d.direction_deg)) {
      var fleche = icone("navigation");                 // pointe vers ou va le vent
      fleche.style.transform = "rotate(" + (d.direction_deg + 180) + "deg)";
      vent.append(fleche);
    }
    vent.append(el("span", "", "Vent ", valeur(connu(d.vent_kmh) ? nombre(d.vent_kmh) + INSECABLE + "km/h" : "inconnu"),
      d.direction ? ", " : null, d.direction ? valeur(d.direction) : null));
    var tete = [vedette(nombre(r), "km/h", el("span", "", "Rafale"),
      niveau ? pastille(niveau) : null)];
    if (niveau) {
      var j = jauge(r, niveau[0]);                         // 0 a 100 km/h, butee au-dela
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

  var MODES = { entree: "Entrée", sortie: "Sortie", mixte: "Mixte" };

  function portes(noeud, d, c) {
    if (!d.direct || !d.totaux) return sansDonnees(noeud, c);
    var graves = (d.alertes || []).filter(function (a) { return a.niveau !== "info"; });
    var bilan = bilanPortes(d.alertes, d.portes);
    function debit(v) { return valeur(connu(v) ? nombre(v) + "/h" : "inconnu"); }
    var lignes = (d.alertes || []).map(function (a) {
      var t = ALERTES[a.niveau] ? a.niveau : "neutre";
      return ligne(icone(TEINTES[t], "ecb-t-" + t), a.porte, valeur(a.texte), valeur(a.quand));
    }).concat((d.portes || []).map(function (p) {
      if (p.fermee) return ligne(icone("lock"), p.porte, valeur("Fermée"), "");
      var n = etatPorte(p);
      var passages = connu(p.debit.entree) && connu(p.debit.sortie) ? p.debit.entree + p.debit.sortie : null;
      return ligne(icone(TEINTES[n[0]], "ecb-t-" + n[0]), p.porte,
        phrase(MODES[p.mode] ? valeur(MODES[p.mode]) : "Sens inconnu", ", ", mot([n[0], n[1].toLowerCase()]),
          connu(p.charge) ? ", " : null, connu(p.charge) ? valeur(Math.round(p.charge * 100) + INSECABLE + "%") : null,
          connu(p.charge) ? " de la capacité" : null),
        debit(passages));
    }));
    poser(noeud, c, [
      vedette(nombre(d.alertes ? graves.length : null), null, el("span", "", pluriel(graves.length, "alerte")),
        bilan ? pastille(bilan) : null),
      el("div", "ecb-comptes", phrase("Entrée ", debit(d.totaux.debit_entree)),
        phrase("Sortie ", debit(d.totaux.debit_sortie)))], lignes);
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

  function parkings(noeud, d, c) {
    if (!d.direct || !d.terrains.length) return sansDonnees(noeud, c);
    var classes = classerTerrains(d.terrains, c.reponse.limite_s, c.maintenant);
    function taux(t) { return connu(t.taux) ? nombre(t.taux) + INSECABLE + "%" : "inconnu"; }
    function places(t) {
      return phrase(connu(t.occupe) ? valeur(nombre(t.occupe)) : "occupation inconnue",
        connu(t.capacite) ? " sur " + nombre(t.capacite) : null);
    }
    var lignes = classes.terrains.map(function (t) {
      var n = etatRemplissage(t);
      var l = ligne(icone(t.type === "camping" ? "camping" : "local_parking"), t.nom,
        t.perime ? (t.releve_a ? "périmé, relevé de " + heure(t.releve_a) : "aucun relevé")
          : phrase(t.type + ", ", places(t)),
        el("span", "ecb-taux", n && !t.perime ? icone(TEINTES[n[0]], "ecb-t-" + n[0]) : null, valeur(taux(t))));
      if (t.perime) l.classList.add("ecb-perimee");
      return l;
    });
    var r = classes.rempli;
    var niveau = r && etatRemplissage(r);
    poser(noeud, c, [r
      ? vedette(nombre(r.taux), "%", el("span", "", r.nom + ", " + r.type), niveau ? pastille(niveau) : null)
      : el("div", "ecb-fait ecb-inconnu", icone("help"), "Aucun taux à jour"),
      r ? el("div", "ecb-secondaire", places(r)) : null],
    r ? lignes.filter(function (l, i) { return classes.terrains[i] !== r; }) : lignes);
  }

  function temps_acces(noeud, d, c) {
    if (!d.terrains.length) {
      noeud.replaceChildren(message("Aucun temps d'accès relevé", "do_not_disturb_on"));
      return;
    }
    function minutes(s) { return Math.round(s / 60); }
    function trajet(t) {
      return t.currentTime > 0 ? phrase(valeur(duree(minutes(t.currentTime))), t.partiel ? " sur les tronçons mesurés" : " de trajet") : "trajet inconnu";
    }
    var axes = classerAxes(d.terrains);
    var pire = axes[0];
    poser(noeud, c, [vedette(retardAxe(pire), "min", el("span", "", pire.terrain + ", " + sensAxe(pire)), pastille(etatAxe(pire))),
      phrase(trajet(pire), pire.historicTime ? ", " + duree(minutes(pire.historicTime)) + " d'habitude" : ", sans temps habituel")],
    axes.slice(1).map(function (t) {
      var n = etatAxe(t);
      var r = retardAxe(t);
      return ligne(icone(TEINTES[n[0]], "ecb-t-" + n[0]), t.terrain + ", " + sensAxe(t), phrase(mot(n), ", ", trajet(t)),
        valeur(r === "inconnu" ? r : r + INSECABLE + "min"));
    }));
  }

  function trafic(noeud, d, c) {
    var v = etatTrafic(d);
    var n = d.comptes;
    function compte(v, mot) { return el("span", "ecb-compte" + (v ? "" : " ecb-nul"), valeur(nombre(v)), " " + pluriel(v, mot)); }
    poser(noeud, c, [
      el("div", "ecb-verdict ecb-t-" + v.teinte, icone(TEINTES[v.teinte]), mot([v.teinte, v.mot])),
      v.note ? el("div", "ecb-secondaire", mot([v.teinte, v.note])) : null,
      el("div", "ecb-comptes", compte(n.ACCIDENT, "accident"), compte(n.JAM, "bouchon"), compte(n.HAZARD, "danger"))],
    d.accidents.map(function (a) {
      return ligne(icone("car_crash", "ecb-t-critique"), a.rue || "Rue inconnue", a.ville || "Ville inconnue",
        heureOu(a.signale_a, "heure inconnue"));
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
        d.plus_anciennes > 0 ? el("span", "ecb-note", "hors ", valeur(nombre(d.plus_anciennes)), " de plus de 30 jours") : null),
      niveaux],
    d.fiches.map(function (f) {
      var u = URGENCES.filter(function (x) { return x[0] === f.urgence; })[0];
      var categorie = (f.categorie || "").replace(/^PC[OS]\./, "");
      return ligne(u ? el("b", "ecb-urgence ecb-t-" + u[1], u[0]) : el("span", "ecb-nul", "-"),
        f.texte || "Sans texte", [f.zone, CATEGORIES[categorie] || categorie].filter(Boolean).join(", "),
        f.ouverte_a && c.maintenant - Date.parse(f.ouverte_a) >= 1440 * MIN ? valeur(ilYA(f.ouverte_a, c.maintenant))
          : heureOu(f.ouverte_a, "heure inconnue"));
    }), Math.max(0, d.total - d.fiches.length));
  }

  function intrusions(noeud, d, c) {
    var t = d.totaux;
    var etat = bilanIntrusions(d.en_cours, d.a_traiter, d.surveillance)[0];
    var active = surveille(d.surveillance);
    var surveillance = texteSurveillance(d.surveillance);
    poser(noeud, c, [
      vedette(nombre(d.en_cours), null, el("span", "ecb-pastille ecb-t-" + etat, icone(TEINTES[etat]), el("span", "", "en cours")),
        el("span", "ecb-pastille" + (d.a_traiter > 0 ? " ecb-t-vigilance" : ""), icone("pending_actions"),
          el("span", "", valeur(aTraiter(d.a_traiter)), " à traiter"))),
      el("div", "ecb-fait", icone(active ? "videocam" : "videocam_off"), active ? valeur(surveillance) : el("span", "", surveillance)),
      el("div", "ecb-fait ecb-secondaire", phrase("Depuis minuit : ", valeur(nombre(t.intrusions)), " (", valeur(nombre(t.human)),
        " " + pluriel(t.human, "piéton") + ", ", valeur(nombre(t.vehicle)), " " + pluriel(t.vehicle, "véhicule") + ")"))],
    d.liste.map(function (i) {
      var cours = i.statut === "en_cours";
      return ligne(icone(cours ? "crisis_alert" : "pending_actions", "ecb-t-" + (cours ? "critique" : "vigilance")),
        i.camera, phrase(valeur(cours ? "En cours" : "À traiter"), ", " + (i.nature || "nature inconnue")),
        heureOu(i.debut, "heure inconnue"));
    }), intrusionsOmises(d), d.a_traiter > 0 ? "minimum" : "");
  }

  var TIMELINE_MAX = 8;      // plafond du serveur : au-dela, le nombre d'evenements est inconnu

  function timeline(noeud, d, c) {
    if (!d.elements) return sansDonnees(noeud, c);
    var suivants = evenementsAVenir(d.elements, c.maintenant);
    if (!suivants.length) {
      noeud.replaceChildren(message("Rien à venir", "event_available"));
      return;
    }
    function quand(e) { return quandEvenement(e, c.maintenant); }
    function ou(e) {
      if (!e.fin) return e.lieu;
      return phrase(e.lieu ? e.lieu + ", jusqu'à " : "Jusqu'à ", valeur(e.fin));
    }
    var p = suivants[0];
    var delai = dansCombien(p.debut, c.maintenant);
    poser(noeud, c, [
      el("div", "ecb-prochain", el("span", "ecb-delai", valeur(delai)), el("span", "ecb-quand", valeur(quand(p)))),
      el("div", "ecb-titre-evenement", p.titre || "Sans titre"),
      ou(p) ? el("div", "ecb-fait ecb-secondaire", ou(p)) : null],
    suivants.slice(1).map(function (e) { return ligne(valeur(quand(e)), e.titre || "Sans titre", ou(e), ""); }),
    0, d.elements.length >= TIMELINE_MAX ? "inconnu" : "");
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
      lignes.push(ligne(repere, g.nom, phrase(valeur(nombre(g.engagees)), " " + pluriel(g.engagees, "engagée") + ", ",
        valeur(nombre(g.libres)), " " + pluriel(g.libres, "libre")), phrase(valeur(nombre(g.en_ligne)), " / " + g.total)));
      if (c.detail) g.unites.forEach(function (u) {
        var l = ligne("", u.nom, ACTIVITES[u.activite] ? valeur(ACTIVITES[u.activite]) : "Activité inconnue",
          valeur(u.en_ligne ? "en ligne" : "hors ligne"));
        l.classList.add("ecb-unite");
        lignes.push(l);
      });
    });
    var n = compterUnites(d.groupes);
    poser(noeud, c, [vedette(nombre(n.en_ligne), "/ " + nombre(n.total), el("span", "", "en ligne"),
      phrase(valeur(nombre(n.engagees)), " " + pluriel(n.engagees, "engagée")))], lignes);
  }

  // radar : fourni par ecrans_radar.js
  var EcransBlocs = {
    meteo: meteo, pluie_vent: pluie_vent, portes: portes, presents: presents, parkings: parkings,
    temps_acces: temps_acces, trafic: trafic, fiches: fiches, intrusions: intrusions,
    timeline: timeline, balises: balises,
    outils: {
      heure: heure, nombre: nombre, duree: duree, dansCombien: dansCombien, ilYA: ilYA,
      jourRelatif: jourRelatif, horaire: horaire, aTraiter: aTraiter, textePluie: textePluie,
      classerTerrains: classerTerrains, compterUnites: compterUnites, texteReste: texteReste,
      intrusionsOmises: intrusionsOmises, etatPorte: etatPorte, bilanPortes: bilanPortes, etatRafale: etatRafale,
      etatRemplissage: etatRemplissage, bilanIntrusions: bilanIntrusions,
      texteSurveillance: texteSurveillance, etatAxe: etatAxe, classerAxes: classerAxes,
      retardAxe: retardAxe, etatTrafic: etatTrafic, vigilance: vigilance,
      evenementsAVenir: evenementsAVenir, quandEvenement: quandEvenement, sensAxe: sensAxe, ciel: ciel,
      pluriel: pluriel, urgences: URGENCES, teintes: TEINTES,
      el: el, icone: icone, message: message, valeur: valeur
    }
  };

  if (typeof module === "object" && module.exports) module.exports = EcransBlocs;
  else window.EcransBlocs = EcransBlocs;
})();
