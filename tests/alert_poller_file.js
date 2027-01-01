// Lance par test_alert_engine_corrections.py. Hors navigateur : DOM minimal, alert_poller.js reel, aucun reseau.
const fs = require("fs"), vm = require("vm");
function Node(tag) {
  this.tag = tag; this.children = []; this.parentNode = null; this.className = ""; this.style = { setProperty() {} };
  this.h = {}; this._t = "";
  this.classList = { add: c => { this.className += " " + c; }, toggle() {}, contains: c => this.className.split(" ").includes(c) };
}
Node.prototype = {
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
  removeChild(c) { this.children = this.children.filter(x => x !== c); c.parentNode = null; },
  addEventListener(e, f) { this.h[e] = f; }, setAttribute() {}, focus() {},
  set textContent(v) { this._t = v; this.children = []; },
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); },
  all(cls) { let o = []; for (const c of this.children) { if ((c.className || "").split(" ").includes(cls)) o.push(c); if (c.all) o = o.concat(c.all(cls)); } return o; },
  querySelector(s) { return this.all(s.replace(":last-child", "").slice(1)).pop() || null; }
};
const body = new Node("body");
const mem = () => { const m = {}; return { getItem: k => m[k] || null, setItem: (k, v) => { m[k] = v; }, removeItem: k => { delete m[k]; } }; };
const win = { __alertPollerPreviewOnly: true, addEventListener() {} };
const ctx = { window: win, document: { body, createElement: t => new Node(t), createTextNode: t => { const n = new Node("#"); n._t = t; return n; }, querySelector: () => null, addEventListener() {} },
  sessionStorage: mem(), localStorage: mem(), setTimeout, clearTimeout, setInterval, clearInterval, console, Intl, Date, JSON, Object, Array, Math, encodeURIComponent, isNaN, fetch: () => new Promise(() => {}) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(require("path").join(__dirname, "../static/js/alert_poller.js"), "utf8"), ctx);
const push = (slug, mode, titre) => win.showCriticalAlert(slug, new Date().toISOString(), titre, null, {}, "id-" + titre, { title: titre, meta: { slug, display_mode: mode } });
const titres = () => body.all("critical-alert-overlay").map(o => o.all("critical-alert-title")[0].textContent);
const clic = (o, txt) => o.all("critical-alert-btn").find(b => b.textContent === txt).h.click();
const att = ms => new Promise(r => setTimeout(r, ms));
const assert = require("assert");
(async () => {
  // Un SOS arrive pendant une alerte affichee, suivi d'une autre alerte dans
  // le meme releve : une seule fenetre a la fois, le SOS d'abord, et chaque
  // bouton ferme bien la sienne.
  push("meteo", "fullscreen", "METEO");
  push("field_sos", "critical", "SOS"); push("trafic", "fullscreen", "TRAFIC");
  const vus = [];
  await att(700);
  for (let i = 0; i < 3; i++) {
    assert.strictEqual(titres().length, 1, "fenetres empilees : " + titres());
    vus.push(titres()[0]);
    const o = body.all("critical-alert-overlay")[0];
    clic(o, o.all("critical-alert-btn").some(b => b.textContent === "Ignorer") ? "Ignorer" : "Compris");
    await att(700);
  }
  assert.deepStrictEqual(vus, ["SOS", "METEO", "TRAFIC"]);
  assert.strictEqual(titres().length, 0);
  // La file repart apres une pause
  push("meteo", "fullscreen", "SUITE");
  assert.deepStrictEqual(Array.from(titres()), ["SUITE"]);
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
