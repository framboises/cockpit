/* Apercu de la montre et controle face aux murs (page /watch-admin).
 *
 * PORTAGE des vues Monkey C (garmin/cockpit-watch/source/*View.mc) : meme
 * payload, memes ordonnees, memes coupes de texte. Une vue modifiee sur la
 * montre doit l'etre ici aussi. La police differe : elle est calee sur les
 * largeurs mesurees au simulateur, a quelques pixels pres.
 *
 * Le tableau de controle ne compare PAS le serveur a lui-meme : la colonne de
 * droite vient des API que lisent les murs, avec les calculs de leurs pages.
 */
(function () {
  'use strict';

  var API = '/api/v1/watch/admin';
  var W = 280, R = 140;
  var DASH = '--';
  var C = { blanc: '#ffffff', gris: '#aaaaaa', sombre: '#7a7a7a', rouge: '#ff3b30',
            orange: '#ff8c1a', jaune: '#ffd400', vert: '#00d455' };
  var NOMS = ['Tableau de bord', 'Alertes', 'Main courante', 'Trafic', 'Meteo',
              'Frequentation', 'Guidage', 'Timeline'];
  var PERIODE_MS = 30000;

  var sim = { data: null, page: 0, sous: 0, ecarts: {}, recuA: 0, enCours: false };

  function $(id) { return document.getElementById(id); }

  // --- Polices : hauteurs mesurees sur fenix8solar51mm -------------------
  var HAUT = { X: 22, S: 34, M: 39, N: 69 };
  var tailles = null;

  function police(px) { return '500 ' + px.toFixed(2) + 'px Outfit, sans-serif'; }

  function calibrer(ctx) {
    if (tailles) { return; }
    ctx.font = police(100);
    // "sans boussole" mesure 108 px en XTINY sur la montre.
    var x = 108 / ctx.measureText('sans boussole').width * 100;
    tailles = { X: x, S: x * HAUT.S / HAUT.X, M: x * HAUT.M / HAUT.X, N: 52 };
  }

  function largeur(ctx, t, f) {
    ctx.font = police(tailles[f]);
    return ctx.measureText(t).width;
  }

  function texte(ctx, x, y, t, f, couleur, justif) {
    ctx.font = police(tailles[f]);
    ctx.fillStyle = couleur;
    ctx.textAlign = justif || 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(t, x, y + HAUT[f] / 2);
  }

  function corde(y, h) {
    var dy = Math.max(Math.abs(y - R), Math.abs(y + h - R));
    return dy >= R ? 0 : 2 * Math.sqrt(R * R - dy * dy);
  }

  function couper(ctx, t, f, dispo) {
    while (t.length > 1 && largeur(ctx, t, f) > dispo) { t = t.slice(0, -1); }
    return t;
  }

  function centre(ctx, y, t, couleur, f) {
    f = f || 'X';
    texte(ctx, W / 2, y, couper(ctx, t, f, corde(y, HAUT[f])), f, couleur);
  }

  // --- Mise en forme (Fmt.mc) --------------------------------------------
  function nul(v) { return v === null || v === undefined; }
  function nb(n) { return nul(n) ? DASH : String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' '); }
  function fixe(n, d) { return nul(n) ? DASH : Number(n).toFixed(d); }
  function deux(n) { return (n < 10 ? '0' : '') + n; }
  function heure(ep) {
    if (nul(ep)) { return DASH; }
    var d = new Date(ep * 1000);
    return deux(d.getHours()) + 'h' + deux(d.getMinutes());
  }
  var JOURS = ['Dim.', 'Lun.', 'Mar.', 'Mer.', 'Jeu.', 'Ven.', 'Sam.'];
  var MOIS = ['Janv.', 'Fevr.', 'Mars', 'Avr.', 'Mai', 'Juin', 'Juil.', 'Aout',
              'Sept.', 'Oct.', 'Nov.', 'Dec.'];
  function jour(ep) {
    if (nul(ep)) { return DASH; }
    var d = new Date(ep * 1000);
    return JOURS[d.getDay()] + ' ' + d.getDate() + ' ' + MOIS[d.getMonth()];
  }
  function ent(n) { return Math.trunc(n); }
  function age(s) {
    if (nul(s)) { return DASH; }
    s = Math.max(0, Math.round(s));
    if (s < 60) { return s + ' s'; }
    if (s < 3600) { return ent(s / 60) + ' min'; }
    if (s < 172800) { return ent(s / 3600) + ' h'; }
    return ent(s / 86400) + ' j';
  }
  function duree(s) {
    if (nul(s)) { return DASH; }
    s = Math.max(0, s);
    var m = ent(s / 60), r = s % 60;
    if (m > 0) { return r === 0 ? m + 'm' : m + 'm ' + deux(r) + 's'; }
    return s + 's';
  }
  function retard(s) {
    if (nul(s)) { return DASH; }
    s = Math.max(0, s);
    var m = ent(s / 60), r = s % 60;
    if (m > 0 && r > 0) { return '+' + m + 'm ' + r + 's'; }
    return m > 0 ? '+' + m + 'm' : '+' + r + 's';
  }
  function delai(ep, now) {
    var s = ep - now;
    if (s < 60) { return 'maintenant'; }
    return s < 3600 ? 'dans ' + ent(s / 60) + ' min' : 'dans ' + ent(s / 3600) + ' h';
  }
  function niveau(n) {
    return n >= 3 ? C.rouge : n === 2 ? C.orange : n === 1 ? C.jaune : C.vert;
  }
  var VERDICTS = ['FLUIDE', 'VIGILANCE', 'TENSION', 'CRITIQUE'];
  function verdict(vd) { return nul(vd) ? DASH : VERDICTS[Math.min(3, vd)]; }
  var VIGILANCES = [null, 'JAUNE', 'ORANGE', 'ROUGE'];

  // --- Elements communs ---------------------------------------------------
  function maintenant() {
    return sim.data ? sim.data.maintenant + (Date.now() - sim.recuA) / 1000 : 0;
  }

  function pied(ctx, bloc, suffixe) {
    var t = bloc ? 'maj ' + age(nul(bloc.t) ? null : maintenant() - bloc.t) : 'indisponible';
    centre(ctx, W - 22 - 17, t + (suffixe ? '  ' + suffixe : ''), bloc ? C.sombre : C.rouge);
  }

  function pagination(ctx, courante, total) {
    if (total <= 1 || total > 8) { return; }
    var x0 = R + (corde(14, 9) - 20) / 2 - ((total - 1) * 12 + 9);
    for (var i = 0; i < total; i += 1) {
      var x = x0 + i * 12;
      ctx.beginPath();
      ctx.moveTo(x + 3, 14); ctx.lineTo(x + 9, 14);
      ctx.lineTo(x + 6, 23); ctx.lineTo(x, 23); ctx.closePath();
      if (i === courante) { ctx.fillStyle = C.blanc; ctx.fill(); }
      else { ctx.strokeStyle = C.sombre; ctx.lineWidth = 1; ctx.stroke(); }
    }
  }

  function horsEvenement(ctx) {
    texte(ctx, W / 2, R - 17, 'hors evenement', 'S', C.sombre);
  }

  // --- Page 0 : tableau de bord -------------------------------------------
  function pageMain(ctx, d) {
    var st = d.state, al = st.al || [], passe = st.m === 'past';
    var y = 24, titre = st.n || DASH;
    if (al.length) {
      var longue = titre + ' . ' + al.length + (al.length > 1 ? ' alertes' : ' alerte');
      var courte = titre + ' . ' + al.length;
      if (largeur(ctx, longue, 'X') <= corde(y, 22)) { titre = longue; }
      else if (largeur(ctx, courte, 'X') <= corde(y, 22)) { titre = courte; }
    }
    texte(ctx, W / 2, y, titre, 'X', C.gris);
    y += 26;
    texte(ctx, W / 2, y, nb(passe ? st.pk : st.p), 'N', C.blanc);
    y += 71;
    texte(ctx, W / 2, y, passe
      ? (nul(st.pkt) ? 'pic' : 'pic ' + jour(st.pkt) + ' ' + heure(st.pkt))
      : nb(st.e) + ' entrees - ' + (nul(st.er) ? DASH : st.er) + ' pers/h', 'X', C.gris);
    y += 27;
    texte(ctx, W / 2, y, 'WBGT ' + fixe(st.w, 1), 'M',
          nul(st.w) ? C.sombre : niveau(st.wl || 0));
    y += 43;

    var bouts = [], mc = st.mc, vd = st.tr ? st.tr.vd : null, vg = st.me ? st.me.vg : null;
    if (mc) {
      var ouvertes = mc.s[0] + mc.sc[0] + mc.tq[0] + mc.f[0] + mc.o[0];
      if (ouvertes > 0) { bouts.push('MC ' + ouvertes); }
    }
    if (vd >= 1) { bouts.push(verdict(vd)); }
    if (vg >= 1) { bouts.push('VIG ' + VIGILANCES[Math.min(3, vg)]); }
    if (bouts.length) {
      var pire = Math.max(vd || 0, vg || 0);
      centre(ctx, y, bouts.join('   '), pire >= 1 ? niveau(pire) : C.gris);
      y += 24;
    }
    if (!al.length) {
      texte(ctx, W / 2, y, 'RAS', 'X', C.sombre);
    } else {
      al.slice(0, bouts.length ? 1 : 2).forEach(function (a) {
        texte(ctx, W / 2, y, a.m, 'X', niveau(a.l));
        y += 24;
      });
    }
    if (passe) {
      var panne = st.mr === 'sans_releve';
      centre(ctx, 241, panne ? 'aucun releve'
        : st.mr === 'inactif' ? 'live inactif' : 'hors evenement', panne ? C.rouge : C.sombre);
      return;
    }
    var vieux = nul(st.t) ? 0 : maintenant() - st.t;
    centre(ctx, 241, 'compteur ' + age(vieux), vieux > 660 ? C.rouge : C.sombre);
  }

  function pageAlertes(ctx, d) {
    texte(ctx, W / 2, 30, 'ALERTES', 'X', C.blanc);
    var al = d.state.al || [];
    if (!al.length) { texte(ctx, W / 2, 130, 'RAS', 'S', C.sombre); }
    al.forEach(function (a, i) { centre(ctx, 66 + 30 * i, a.m, niveau(a.l)); });
  }

  function icone(ctx, cle, x, y) {
    ctx.save();
    ctx.translate(x, y);
    ctx.lineWidth = 4;
    var tracer = function (chemin, couleur, plein) {
      var p = new Path2D(chemin);
      if (plein) { ctx.fillStyle = couleur; ctx.fill(p); }
      else { ctx.strokeStyle = couleur; ctx.stroke(p); }
    };
    if (cle === 's') { tracer('M13 5h6v22h-6z M5 13h22v6H5z', '#dc2626', true); }
    if (cle === 'sc') { tracer('M16 3 L27 8 V16 C27 22 22 27 16 29 C10 27 5 22 5 16 V8 Z', '#ef4444', true); }
    if (cle === 'tq') { tracer('M21 4 A8 8 0 1 0 27 15 L14 28 L8 22 L21 9 Z', '#f59e0b'); }
    if (cle === 'f') {
      tracer('M9 26 V10 L4 15 M9 10 L14 15 M23 6 V22 L28 17 M23 22 L18 17', '#0d9488');
    }
    ctx.restore();
  }

  function pageMainCourante(ctx, d) {
    centre(ctx, 26, 'MAIN COURANTE', C.gris);
    if (d.state.m === 'past') { horsEvenement(ctx); return; }
    var mc = d.state.mc;
    var paire = function (p) { return p ? p[0] + ' (' + p[1] + ')' : '-- (--)'; };
    var x = (W - corde(58, 34)) / 2 + 6;
    ['s', 'sc', 'tq', 'f'].forEach(function (cle, i) {
      icone(ctx, cle, x, 58 + 36 * i);
      texte(ctx, x + 42, 58 + 36 * i, paire(mc && mc[cle]), 'S', C.blanc, 'left');
    });
    texte(ctx, W / 2, 202, '+ ' + paire(mc && mc.o), 'S', C.gris);
    pied(ctx, mc);
  }

  // --- Trafic -------------------------------------------------------------
  function severite(s) {
    if (nul(s)) { return C.sombre; }
    return s >= 4 ? C.rouge : s === 3 ? C.orange : s === 2 ? C.jaune : C.vert;
  }
  var STATUTS = ['fluide', 'dense', 'ralenti', 'fort ralenti', 'bouchon'];

  function pageTrafic(ctx, d, sous, total) {
    var tr = d.state.tr, axes = (tr && tr.r) || [];
    if (sous === 0) {
      var vd = tr ? tr.vd : null;
      texte(ctx, W / 2, 34, verdict(vd), 'M', nul(vd) ? C.sombre : niveau(vd));
      [['ac', 'accident', C.rouge], ['jm', 'bouchon', C.orange], ['hz', 'danger', C.jaune]]
        .forEach(function (l, i) {
          var n = tr ? tr[l[0]] : null;
          texte(ctx, W / 2, 82 + 40 * i, (nul(n) ? DASH : n) + ' ' + l[1] + (n > 1 ? 's' : ''),
                'S', n > 0 ? l[2] : C.sombre);
        });
      var t = 'aucun axe rapporte', coul = C.sombre;
      if (!tr) { t = 'source indisponible'; }
      else if (axes.length) {
        var pire = axes.reduce(function (a, b) { return (b[3] || 0) > (a[3] || 0) ? b : a; });
        if (pire[3] > 0) {
          t = pire[0] + ' -- ' + STATUTS[Math.min(4, pire[3])];
          coul = severite(pire[3]);
        } else { t = nul(vd) ? 'releves trop anciens' : axes.length + ' axes, tous fluides'; }
      }
      centre(ctx, 206, t, coul);
    } else {
      var debut = (sous - 1) * 4, vus = axes.slice(debut, debut + 4);
      centre(ctx, 26, 'AXES ' + (vus.length > 1 ? (debut + 1) + '-' : '')
                      + (debut + vus.length) + ' / ' + axes.length, C.gris);
      vus.forEach(function (axe, i) {
        var y = 58 + 46 * i, demi = (corde(y, 22) - 16) / 2, place = demi * 2;
        var fl = axe[4] || 0;
        if (fl) {
          var badge = fl & 1 ? 'ACC' : fl & 2 ? 'BOU' : 'DGR';
          texte(ctx, R + demi, y, badge, 'X', fl & 1 ? C.rouge : fl & 2 ? C.orange : C.jaune, 'right');
          place -= largeur(ctx, badge, 'X') + 6;
        }
        texte(ctx, R - demi, y, couper(ctx, axe[0], 'X', place), 'X', C.blanc, 'left');
        demi = (corde(y + 19, 22) - 16) / 2;
        texte(ctx, R + demi, y + 19, retard(axe[5]), 'X', severite(axe[3]), 'right');
        texte(ctx, R - demi, y + 19, axe[1] === 'i' ? 'ENT' : axe[1] === 'o' ? 'SOR' : '',
              'X', C.sombre, 'left');
        texte(ctx, R, y + 19, duree(axe[2]), 'X', C.blanc);
      });
    }
    pied(ctx, tr, total > 1 ? (sous + 1) + '/' + total : null);
  }

  // --- Meteo --------------------------------------------------------------
  function aVenir(liste, validite) {
    return (liste || []).filter(function (l) { return l[0] + validite > maintenant(); });
  }
  function heuresMeteo(d) { return aVenir(d.meteo && d.meteo.h, 3600); }
  function joursMeteo(d) { return aVenir(d.meteo && d.meteo.j, 43200); }
  function pluie(mm) { return nul(mm) ? DASH : mm < 0.05 ? '-' : fixe(mm, 1); }
  function valeur(n) { return n >= 1 ? niveau(n) : C.blanc; }

  function couperConsigne(ctx, t, dispos) {
    var lignes = [], reste = t, sep = t.indexOf(' — ');
    if (sep >= 0 && largeur(ctx, t.slice(0, sep), 'X') <= dispos[0]) {
      lignes.push(t.slice(0, sep));
      reste = t.slice(sep + 3);
    }
    while (reste && lignes.length < dispos.length) {
      var dispo = dispos[lignes.length];
      if (largeur(ctx, reste, 'X') <= dispo) { lignes.push(reste); break; }
      var pos = reste.length;
      do { pos = reste.lastIndexOf(' ', pos - 1); }
      while (pos > 0 && largeur(ctx, reste.slice(0, pos), 'X') > dispo);
      if (pos <= 0) { lignes.push(couper(ctx, reste, 'X', dispo)); break; }
      lignes.push(reste.slice(0, pos));
      reste = reste.slice(pos + 1);
    }
    return lignes;
  }

  function meteoMaintenant(ctx, me) {
    var y = 24;
    centre(ctx, y, 'METEO', C.gris);
    y += 24;
    if (me && me.vg >= 1) {
      centre(ctx, y, 'VIGILANCE ' + VIGILANCES[Math.min(3, me.vg)], niveau(me.vg));
      y += 24;
    }
    var m = me || {};
    texte(ctx, W / 2, y, nul(m.tc) ? DASH : fixe(m.tc, 1) + ' C', 'M', C.blanc);
    y += 41;
    centre(ctx, y, 'actuel : vent ' + fixe(m.v, 0) + ', rafales ' + fixe(m.rf, 0) + ' km/h', C.gris);
    y += 24;
    var mmh = nul(m.pm) ? DASH : fixe(m.pm, 1) + ' mm/h';
    if (!me) { centre(ctx, y, 'pluie --', C.sombre); }
    else if (nul(m.pl) && (nul(m.t) || maintenant() - m.t > 3600)) {
      centre(ctx, y, 'pluie : radar muet', C.sombre);
    }
    else if (nul(m.pl)) { centre(ctx, y, 'pas de pluie attendue', C.sombre); }
    else {
      centre(ctx, y, (m.pl === 0 ? 'pluie en cours (' : 'pluie dans ' + m.pl + ' min (')
                     + mmh + ')', C.blanc);
    }
    y += 24;
    if (!me) { centre(ctx, y, DASH, C.sombre); }
    else if (!m.cn) { centre(ctx, y, 'aucune consigne', C.sombre); }
    else {
      couperConsigne(ctx, m.cn, [corde(y, 22), corde(y + 20, 22), corde(y + 40, 22)])
        .forEach(function (l, i) { centre(ctx, y + 20 * i, l, niveau(m.cl)); });
    }
  }

  function pageMeteo(ctx, d, sous, total) {
    var hs = heuresMeteo(d), js = joursMeteo(d), ecransH = Math.ceil(hs.length / 6);
    if (sous === 0) {
      meteoMaintenant(ctx, d.state.me);
      pied(ctx, d.state.me);
    } else if (sous <= ecransH) {
      centre(ctx, 26, 'PAR HEURE', C.gris);
      texte(ctx, R - 32, 50, 'temp', 'X', C.sombre, 'right');
      texte(ctx, R + 24, 50, 'mm', 'X', C.sombre, 'right');
      texte(ctx, R + 102, 50, 'vent/raf', 'X', C.sombre, 'right');
      hs.slice((sous - 1) * 6, sous * 6).forEach(function (h, i) {
        var y = 74 + 26 * i, raf = fixe(h[4], 0), sec = !nul(h[2]) && h[2] < 0.05;
        texte(ctx, R - 100, y, heure(h[0]).slice(0, 3), 'X', C.gris, 'left');
        texte(ctx, R - 32, y, fixe(h[1], 0), 'X', C.blanc, 'right');
        texte(ctx, R + 24, y, pluie(h[2]), 'X', sec ? C.sombre : valeur(h[6]), 'right');
        texte(ctx, R + 102, y, raf, 'X', valeur(h[5]), 'right');
        texte(ctx, R + 102 - largeur(ctx, raf, 'X'), y, fixe(h[3], 0) + '/', 'X', C.gris, 'right');
      });
      pied(ctx, { t: sim.data.maintenant });
    } else {
      var debut = (sous - 1 - ecransH) * 4;
      centre(ctx, 26, js[debut][7] === 1 ? 'TENDANCE' : 'PAR JOUR', C.gris);
      js.slice(debut, debut + 4).forEach(function (j, i) {
        var y = 54 + 46 * i, demi = corde(y, 22) / 2 - 8;
        texte(ctx, R - demi, y, jour(j[0]), 'X', C.blanc, 'left');
        texte(ctx, R + demi, y, (nul(j[1]) ? DASH : j[1]) + ' / ' + (nul(j[2]) ? DASH : j[2]) + ' C',
              'X', C.blanc, 'right');
        demi = corde(y + 19, 22) / 2 - 8;
        texte(ctx, R + demi, y + 19, 'raf. ' + fixe(j[4], 0), 'X', valeur(j[5]), 'right');
        var sec = !nul(j[3]) && j[3] < 0.05, p = sec ? 'sec' : pluie(j[3]) + ' mm';
        texte(ctx, R + 34, y + 19, p, 'X', sec ? C.sombre : C.blanc, 'right');
        texte(ctx, R - demi, y + 19,
              couper(ctx, j[6] || '', 'X', 34 + demi - 6 - largeur(ctx, p, 'X')), 'X', C.gris, 'left');
      });
      pied(ctx, { t: sim.data.maintenant });
    }
    pagination(ctx, sous, total);
  }

  // --- Frequentation, guidage, timeline -----------------------------------
  function pageFrequentation(ctx, d) {
    var st = d.state, f = st.st || {};
    centre(ctx, 26, 'FREQUENTATION', C.gris);
    if (st.m === 'past') { horsEvenement(ctx); return; }
    texte(ctx, W / 2, 52, 'pic du jour', 'X', C.gris);
    texte(ctx, W / 2, 76, nb(f.pj), 'N', C.blanc);
    texte(ctx, W / 2, 147, f.ph ? 'a ' + f.ph : DASH, 'X', C.gris);
    var delta = nul(f.pj) || !f.n1 ? null : Math.round((f.pj - f.n1) * 100 / f.n1);
    texte(ctx, W / 2, 171, 'N-1 ' + nb(f.n1) + ' (' + (delta === null ? DASH
      : (delta > 0 ? '+' : '') + delta + '%') + ')', 'S', C.blanc);
    var t = 'edition ' + nb(st.pk) + ' . ' + jour(st.pkt) + ' ' + heure(st.pkt);
    if (largeur(ctx, t, 'X') > corde(207, 22)) {
      t = 'ed. ' + nb(st.pk) + ' ' + jour(st.pkt) + ' ' + heure(st.pkt);
    }
    centre(ctx, 207, t, C.gris);
    pied(ctx, st.st);
  }

  function pageGuidage(ctx, d) {
    var gd = d.state.gd;
    centre(ctx, 26, 'GUIDAGE', C.gris);
    if (!gd) {
      texte(ctx, W / 2, 106, 'aucun point', 'S', C.sombre);
      texte(ctx, W / 2, 146, 'envoye depuis le cockpit', 'X', C.sombre);
      texte(ctx, W / 2, 174, 'START l\'enregistrera', 'X', C.sombre);
      return;
    }
    // La position du porteur n'existe que sur la montre.
    ctx.beginPath(); ctx.arc(R, 112, 30, 0, 2 * Math.PI);
    ctx.strokeStyle = C.sombre; ctx.lineWidth = 3; ctx.stroke();
    texte(ctx, W / 2, 160, DASH, 'M', C.blanc);
    centre(ctx, 201, gd.n || '', C.gris);
    centre(ctx, 241, 'recherche GPS', C.sombre);
  }

  function libelle(ctx, v, f, dispo) {
    var suffixe = v[3] > 1 ? ' (' + v[3] + ')' : '';
    return couper(ctx, v[1] || '', f, dispo - (suffixe ? largeur(ctx, suffixe, f) : 0)) + suffixe;
  }
  function urgence(ep) {
    var s = ep - maintenant();
    return s < 300 ? C.rouge : s < 1800 ? C.orange : C.blanc;
  }

  function pageTimeline(ctx, d, sous, total) {
    var tl = d.tl || [], now = maintenant();
    if (sous === 0) {
      centre(ctx, 26, 'PROCHAIN', C.gris);
      var v = tl[0] || d.state.nx;
      if (!v) { texte(ctx, W / 2, 123, 'rien de prevu', 'S', C.sombre); }
      else {
        texte(ctx, W / 2, 60, delai(v[0], now), 'M', urgence(v[0]));
        texte(ctx, W / 2, 97, heure(v[0]), 'X', C.sombre);
        centre(ctx, 131, libelle(ctx, v, 'S', corde(131, 34)), C.blanc, 'S');
        if (v[2]) { centre(ctx, 163, v[2], C.gris); }
      }
    } else {
      var debut = (sous - 1) * PAR_TIMELINE, vus = tl.slice(debut, debut + PAR_TIMELINE);
      centre(ctx, 26, 'A VENIR ' + (vus.length > 1 ? (debut + 1) + '-' : '')
                      + (debut + vus.length) + ' / ' + tl.length, C.gris);
      vus.forEach(function (l, i) {
        var y = 58 + 47 * i, demi = (corde(y, 22) - 16) / 2;
        texte(ctx, R - demi, y, heure(l[0]), 'X', urgence(l[0]), 'left');
        texte(ctx, R + demi, y, delai(l[0], now), 'X', urgence(l[0]), 'right');
        centre(ctx, y + 19, libelle(ctx, l, 'X', corde(y + 19, 22)), C.blanc);
      });
    }
    centre(ctx, 241, total > 1 ? (sous + 1) + '/' + total : '12 h a venir', C.sombre);
    pagination(ctx, sous, total);
  }
  var PAR_TIMELINE = 4;

  var PAGES = [pageMain, pageAlertes, pageMainCourante,
    function (ctx, d, s, t) { pageTrafic(ctx, d, s, t); pagination(ctx, s, t); },
    pageMeteo, pageFrequentation, pageGuidage, pageTimeline];

  function nbSous(page) {
    var d = sim.data;
    if (!d) { return 1; }
    if (page === 3) { return 1 + Math.ceil(((d.state.tr && d.state.tr.r) || []).length / 4); }
    if (page === 4) {
      return 1 + Math.ceil(heuresMeteo(d).length / 6) + Math.ceil(joursMeteo(d).length / 4);
    }
    if (page === 7) { return 1 + Math.ceil((d.tl || []).length / PAR_TIMELINE); }
    return 1;
  }

  function dessiner(canvas, page, sous) {
    var taille = canvas.clientWidth || 280, dpr = window.devicePixelRatio || 1;
    canvas.width = canvas.height = Math.round(taille * dpr);
    var ctx = canvas.getContext('2d');
    ctx.scale(canvas.width / W, canvas.width / W);
    calibrer(ctx);
    ctx.beginPath(); ctx.arc(R, R, R, 0, 2 * Math.PI); ctx.clip();
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, W);
    if (sim.data) { PAGES[page](ctx, sim.data, sous, nbSous(page)); }
  }

  function rendre() {
    var total = nbSous(sim.page);
    if (sim.sous >= total) { sim.sous = total - 1; }
    dessiner($('watch-sim-ecran'), sim.page, sim.sous);
    $('watch-sim-nom').textContent = (sim.page + 1) + '/8 — ' + NOMS[sim.page]
      + (total > 1 ? ' (ecran ' + (sim.sous + 1) + '/' + total + ')' : '');
    $('watch-sim-start').disabled = total < 2;
    document.querySelectorAll('.watch-sim-vignette').forEach(function (b, i) {
      b.classList.toggle('is-active', i === sim.page);
      b.setAttribute('aria-pressed', i === sim.page ? 'true' : 'false');
      dessiner(b.querySelector('canvas'), i, 0);
    });
  }

  function aller(page) { sim.page = (page + 8) % 8; sim.sous = 0; rendre(); }

  // --- Controle face aux murs ----------------------------------------------
  function lire(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) { throw new Error(url + ' ' + r.status); }
      return r.json();
    }).catch(function () { return null; });
  }

  // Calculs de templates/circulation.html (alertInZone, classify, computeVerdict).
  function murTrafic(alertes, routes) {
    var n = { ACCIDENT: 0, JAM: 0, HAZARD: 0 }, rad = Math.PI / 180;
    alertes.forEach(function (a) {
      var l = a && a.location;
      if (!l || nul(l.x) || nul(l.y)) { return; }
      var la = 47.93827259819777, dLat = (l.y - la) * rad, dLon = (l.x - 0.2229518934089374) * rad;
      var h = Math.pow(Math.sin(dLat / 2), 2)
        + Math.cos(la * rad) * Math.cos(l.y * rad) * Math.pow(Math.sin(dLon / 2), 2);
      if (2 * 6371 * Math.asin(Math.min(1, Math.sqrt(h))) > 3.5) { return; }
      var t = String(a.type || '').toUpperCase();
      t = t === 'TRAFFIC_JAM' ? 'JAM' : t === 'WEATHERHAZARD' ? 'HAZARD' : t;
      if (t in n) { n[t] += 1; }
    });
    var axes = routes.filter(function (r) { return r.category === 'pkg_aa' || r.tag === 'P'; });
    var pire = axes.reduce(function (max, r) {
      var cur = r.currentTime || 0, hist = r.historicTime || 0;
      if (hist <= 5) { return max; }
      var q = cur / hist, p = nul(r.deltaSeconds) ? Math.max(0, cur - hist) : r.deltaSeconds;
      return Math.max(max, q >= 3 && p >= 600 ? 4 : q >= 2.2 && p >= 300 ? 3
        : q >= 1.6 && p >= 120 ? 2 : q >= 1.35 && p >= 60 ? 1 : 0);
    }, 0);
    return { n: n, axes: axes.length,
             vd: n.ACCIDENT > 0 || pire >= 4 ? 3 : pire === 3 ? 2 : pire === 2 ? 1 : 0 };
  }

  function construireControle(d, murs) {
    var st = d.state, me = st.me || {}, tr = st.tr || {}, L = [];
    // `murLu` faux : l'API du mur n'a pas repondu, il n'y a rien a comparer.
    var ligne = function (nom, montre, mur, murLu, tolerance) {
      var egal = nul(montre) && nul(mur) ? true
        : typeof montre === 'number' && typeof mur === 'number'
          ? Math.abs(montre - mur) <= (tolerance || 0) : montre === mur;
      L.push({ nom: nom, montre: montre, mur: mur,
               etat: !murLu ? 'illisible' : nul(montre) && nul(mur) ? 'vide' : egal ? 'ok' : 'ecart' });
    };
    var info = function (nom, montre, mur, note) {
      L.push({ nom: nom, montre: montre, mur: mur, etat: 'info', note: note });
    };

    // La montre suit le compteur ou l'epingle ; le mur, l'evenement choisi.
    var ici = (d.event || DASH) + ' ' + (d.year || ''), la = (d.cockpit_event || DASH) + ' ' + (d.cockpit_year || '');
    if (ici === la) { ligne('Evenement', ici, la, true); }
    else { info('Evenement', ici, la, 'evenements differents'); }

    if (st.m === 'past') {
      info('Presents', 'hors evenement', null, st.mr === 'sans_releve'
        ? 'comptage actif mais aucun releve recent' : 'comptage en direct arrete');
    } else {
      var z = ((murs.dash && murs.dash.zones) || []).filter(function (x) { return x.is_principal; })[0];
      var f = st.st || {};
      ligne('Presents', st.p, z ? z.current : null, !!z);
      ligne('Pic du jour', f.pj, z ? (z.pic_today || null) : null, !!z);
      ligne('Pic N-1 du jour equivalent', f.n1, z ? z.pic_n1_same_day : null, !!z);
      if (d.event) {
        var c = (murs.pcorg && murs.pcorg.counts) || {}, mc = st.mc || {};
        [['s', 'Secours', ['PCO.Secours']], ['sc', 'Securite', ['PCO.Securite']],
         ['tq', 'Technique', ['PCO.Technique']], ['f', 'Flux', ['PCO.Flux']],
         ['o', 'Autres', ['PCO.Information', 'PCO.MainCourante', 'PCO.Fourriere']]]
          .forEach(function (cat) {
            var o = 0, cl = 0;
            cat[2].forEach(function (k) { if (c[k]) { o += c[k].open; cl += c[k].closed; } });
            ligne('Main courante, ' + cat[1], mc[cat[0]] ? mc[cat[0]][0] + ' (' + mc[cat[0]][1] + ')' : null,
                  o + ' (' + cl + ')', !!murs.pcorg);
          });
      }
    }

    var t = murs.alertes && murs.routes ? murTrafic(murs.alertes, murs.routes.routes || []) : null;
    ligne('Trafic, verdict', nul(tr.vd) ? null : VERDICTS[tr.vd], t && VERDICTS[t.vd], !!t);
    ligne('Trafic, accidents', tr.ac, t && t.n.ACCIDENT, !!t);
    ligne('Trafic, bouchons', tr.jm, t && t.n.JAM, !!t);
    ligne('Trafic, dangers', tr.hz, t && t.n.HAZARD, !!t);
    ligne('Trafic, axes suivis', tr.r ? tr.r.length : null, t && Math.min(18, t.axes), !!t);

    var m = murs.meteo, a = (m && m.actuel) || {}, p = (m && m.prochaine_pluie) || {};
    ligne('Temperature', me.tc, a.temperature_c, !!m, 0.05);
    ligne('Vent moyen, heure en cours', me.v, a.vent_moyen_kmh, !!m, 0.05);
    ligne('Rafales, heure en cours', me.rf, a.vent_rafale_kmh, !!m, 0.05);
    ligne('WBGT', st.w, a.wbgt_c, !!m, 0.06);
    ligne('Pluie dans (min)', me.pl, p.attendue ? p.dans_min : null, !!m, 1);
    var hs = (d.meteo && d.meteo.h) || [], blocs = (m && m.prochaines) || [];
    var max = function (l, cle) {
      return l.reduce(function (x, h) { return nul(h[cle]) ? x : Math.max(nul(x) ? 0 : x, h[cle]); }, null);
    };
    ligne('Rafale maximale, 12 h a venir', d.meteo && d.meteo.h ? max(hs, 4) : null,
          max(blocs, 'vent_rafale_kmh'), !!m, 0.1);
    ligne('Pluie maximale, 12 h a venir', d.meteo && d.meteo.h ? max(hs, 2) : null,
          max(blocs, 'pluie_mm'), !!m, 0.1);

    if (murs.actives && murs.config) {
      var suivies = {};
      (murs.config.config.alerts || []).forEach(function (r) { suivies[r.slug] = true; });
      var envoyees = murs.actives.filter(function (x) { return suivies[x.definition_slug]; }).length;
      var recues = (st.al || []).filter(function (x) { return x.m !== 'Test depuis Cockpit'; }).length;
      ligne('Alertes en cours, regles cochees', recues, Math.min(5, envoyees), true);
      if (murs.actives.length > envoyees) {
        info('Alertes en cours, regles non cochees', 0, murs.actives.length - envoyees,
             'non envoyees a la montre, par reglage');
      }
    }
    return L;
  }

  function aff(v) {
    if (nul(v)) { return DASH; }
    return typeof v === 'number' ? (v % 1 ? v.toFixed(1) : nb(v)) : String(v);
  }

  // Montre et murs sont lus a quelques secondes d'intervalle : un ecart n'est
  // affirme que s'il tient sur deux lectures de suite.
  function rendreControle(lignes) {
    var MOTS = { ok: ['Identique', 'is-active'], ecart: ['Ecart', 'is-revoked'],
                 attente: ['A confirmer', 'is-attente'], vide: ['Aucune donnee', 'is-info'], info: ['A savoir', 'is-info'],
                 illisible: ['Mur illisible', 'is-attente'] };
    var tbody = document.querySelector('#watch-controle-table tbody'), suivants = {}, n = { ok: 0, ecart: 0 };
    tbody.textContent = '';
    lignes.forEach(function (l) {
      var etat = l.etat;
      if (etat === 'ecart') {
        suivants[l.nom] = true;
        if (!sim.ecarts[l.nom]) { etat = 'attente'; }
      }
      if (etat in n) { n[etat] += 1; }
      var tr = document.createElement('tr');
      [l.nom, aff(l.montre), aff(l.mur)].forEach(function (v) {
        var td = document.createElement('td');
        td.textContent = v;
        tr.appendChild(td);
      });
      var td = document.createElement('td'), pastille = document.createElement('span');
      pastille.className = 'watch-admin-pill ' + MOTS[etat][1];
      pastille.textContent = MOTS[etat][0];
      td.appendChild(pastille);
      if (etat === 'vide') { l.note = 'ni sur la montre, ni sur les murs'; }
      if (l.note) { td.appendChild(document.createTextNode(' ' + l.note)); }
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
    sim.ecarts = suivants;
    $('watch-controle-bilan').textContent = n.ok + ' valeurs identiques, ' + n.ecart
      + (n.ecart > 1 ? ' ecarts' : ' ecart') + '. Lu a ' + new Date().toLocaleTimeString('fr-FR') + '.';
  }

  function actualiser() {
    if (sim.enCours) { return; }
    sim.enCours = true;
    var choix = $('watch-guidage-token');
    lire(API + '/apercu?montre=' + encodeURIComponent((choix && choix.value) || '')).then(function (d) {
      if (!d || !d.ok) {
        // Ne jamais laisser un ancien ecran passer pour l'etat courant.
        sim.data = null;
        rendre();
        document.querySelector('#watch-controle-table tbody').textContent = '';
        $('watch-controle-bilan').textContent = 'Apercu indisponible : le serveur n\'a pas repondu.';
        return null;
      }
      sim.data = d;
      sim.recuA = Date.now();
      rendre();
      var q = '?event=' + encodeURIComponent(d.event || '') + '&year=' + encodeURIComponent(d.year || '');
      var direct = d.state.m !== 'past' && d.event;
      return Promise.all([
        direct ? lire('/api/live-controle/dashboard' + q) : null,
        direct ? lire('/api/pcorg/stats' + q + '&period=all') : null,
        lire('/alerts'), lire('/trafic/all_routes'), lire('/api/meteo/mur'),
        lire('/api/active-alerts'), lire(API + '/config')
      ]).then(function (r) {
        rendreControle(construireControle(d, {
          dash: r[0], pcorg: r[1], alertes: Array.isArray(r[2]) ? r[2] : null,
          routes: r[3], meteo: r[4], actives: Array.isArray(r[5]) ? r[5] : null, config: r[6] }));
      });
    }).catch(function (e) {
      $('watch-controle-bilan').textContent = 'Controle impossible : ' + e.message;
    }).then(function () { sim.enCours = false; });
  }

  document.addEventListener('DOMContentLoaded', function () {
    var bande = $('watch-sim-vignettes');
    NOMS.forEach(function (nom, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'watch-sim-vignette';
      b.appendChild(document.createElement('canvas'));
      b.appendChild(document.createTextNode(nom));
      b.addEventListener('click', function () { aller(i); });
      bande.appendChild(b);
    });
    $('watch-sim-prec').addEventListener('click', function () { aller(sim.page - 1); });
    $('watch-sim-suiv').addEventListener('click', function () { aller(sim.page + 1); });
    $('watch-sim-start').addEventListener('click', function () {
      sim.sous = (sim.sous + 1) % nbSous(sim.page);
      rendre();
    });
    $('watch-sim-maj').addEventListener('click', actualiser);
    $('watch-guidage-token').addEventListener('change', actualiser);
    window.addEventListener('resize', rendre);
    // La police est chargee en differe : calibrer avant elle fausserait les coupes.
    var pret = document.fonts && document.fonts.load
      ? document.fonts.load('500 20px Outfit').catch(function () {}) : Promise.resolve();
    pret.then(actualiser);
    setInterval(function () { if (!document.hidden) { actualiser(); } }, PERIODE_MS);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) { actualiser(); } });
  });

  // Pour la recette en console, et pour rafraichir apres une alerte d'essai.
  window.WatchSimulation = { actualiser: actualiser, aller: aller };
}());
