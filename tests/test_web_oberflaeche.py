"""Tests für die Oberfläche von Kartenbot Web (web/static/app.js).

app.js läuft im Browser. Hier läuft die echte Datei in Node: mit einer kleinen
Nachbildung der Seite (gerade so viel DOM, wie app.js benutzt) und einem
nachgeahmten Server. Geprüft wird, was beim Klicken wirklich passiert - welche
Anfragen hinausgehen und was auf der Seite steht.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from services.card_validation import ALLOWED_BUTTON_STYLES

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "web" / "static"
NODE = shutil.which("node")

# Browser-Nachbildung. Danach folgt der Ablauf des einzelnen Tests, der sein
# Ergebnis mit ergebnis(...) ausgibt.
GERUEST = r"""
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const STATIC = process.argv[2];
const ENT = { amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" };
const entwerte = (s) => s.replace(/&(amp|lt|gt|quot|#39);/g, (_, n) => ENT[n]);
const LEER = new Set(['input', 'img', 'br', 'link', 'meta', 'hr']);
const kamel = (s) => s.replace(/-(\w)/g, (_, c) => c.toUpperCase());

class Ereignis {
  constructor(type, init = {}) { this.type = type; Object.assign(this, init); }
  preventDefault() {}
}
class Text { constructor(t) { this.text = t; } get textContent() { return this.text; } }

class Element {
  constructor(tag) {
    this.tag = tag; this.attr = {}; this.dataset = {}; this.children = []; this.parent = null;
    this.hoerer = {}; this.faenger = {}; this.style = {}; this.scrollTop = 0;
    this.hidden = false; this.checked = false; this.disabled = false; this.open = false;
    this.className = '';
    const el = this;
    this.classList = {
      contains: (c) => el.className.split(/\s+/).includes(c),
      add: (c) => { if (!this.classList.contains(c)) el.className += ` ${c}`; },
      remove: (c) => { el.className = el.className.split(/\s+/).filter((x) => x !== c).join(' '); },
      toggle: (c, an = !this.classList.contains(c)) => this.classList[an ? 'add' : 'remove'](c),
    };
  }
  setAttribute(n, w) {
    this.attr[n] = String(w);
    if (n === 'class') this.className = w;
    else if (n === 'id') this.id = w;
    else if (n === 'value') this._wert = w;
    else if (n === 'src') this.src = w;
    else if (['hidden', 'checked', 'disabled', 'selected', 'open'].includes(n)) this[n] = true;
    else if (n.startsWith('data-')) this.dataset[kamel(n.slice(5))] = String(w);
  }
  // Wie im Browser: Ohne gewaehlten Eintrag gilt der erste einer Auswahl.
  get value() {
    if (this.tag === 'select' && this._wert === undefined) {
      const o = this.querySelectorAll('option');
      const g = o.filter((x) => x.selected).pop() || o[0];
      return g ? g.value : '';
    }
    if (this._wert !== undefined) return this._wert;
    return ['option', 'textarea'].includes(this.tag) ? this.textContent.trim() : '';
  }
  set value(w) { this._wert = String(w); }
  get textContent() { return this.children.map((c) => c.textContent).join(''); }
  set textContent(t) { this.leere(); this.children = [new Text(String(t))]; }
  get innerHTML() { return this._html || ''; }
  set innerHTML(h) { this._html = h; this.leere(); lies(h, this); }
  leere() { this.children.forEach((c) => { c.parent = null; }); this.children = []; }
  get isConnected() { return seite.contains(this); }
  contains(el) { for (let p = el; p; p = p.parent) if (p === this) return true; return false; }
  get lastElementChild() { return this.children.filter((c) => c instanceof Element).pop(); }
  appendChild(k) { k.parent = this; this.children.push(k); return k; }
  prepend(k) { k.parent = this; this.children.unshift(k); }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this);
    this.parent = null;
  }
  replaceWith(neu) {
    this.parent.children = this.parent.children.map((c) => (c === this ? neu : c));
    neu.parent = this.parent; this.parent = null;
  }
  // Mit fang=true wie im Browser: Das Ereignis kommt auf dem Hinweg vorbei,
  // auch wenn es nicht aufsteigt (so meldet sich ein Bild, das nicht laedt).
  addEventListener(t, f, fang) {
    const wo = fang ? this.faenger : this.hoerer;
    (wo[t] = wo[t] || []).push(f);
  }
  dispatchEvent(e) {
    if (!e.target) {
      e.target = this;
      const weg = [];
      for (let p = this; p; p = p.parent) weg.unshift(p);
      weg.forEach((p) => (p.faenger[e.type] || []).forEach((f) => f.call(p, e)));
    }
    e.currentTarget = this;
    (this.hoerer[e.type] || []).forEach((f) => f.call(this, e));
    if (e.bubbles && this.parent) this.parent.dispatchEvent(e);
    e.currentTarget = null;
    return true;
  }
  click() { this.dispatchEvent(new Ereignis('click', { bubbles: true })); }
  focus() { seite.activeElement = this; }
  scrollIntoView() {}
  matches(sel) { return sel.split(',').some((s) => this.passt(s.trim())); }
  alle() { return this.children.flatMap((c) => (c instanceof Element ? [c, ...c.alle()] : [])); }
  passt(einfach) {
    const rest = einfach.replace(/:not\((.*?)\)|\[([\w-]+)(?:="([^"]*)")?\]|:checked|[#.]?[\w-]+/g, (teil, nicht, n, w) => {
      let ok;
      if (nicht) ok = !this.passt(nicht);
      else if (n === 'hidden' || n === 'open') ok = this[n];
      else if (n) ok = n in this.attr && (w === undefined || this.attr[n] === w);
      else if (teil === ':checked') ok = this.checked;
      else if (teil[0] === '#') ok = this.id === teil.slice(1);
      else if (teil[0] === '.') ok = this.classList.contains(teil.slice(1));
      else ok = this.tag === teil;
      return ok ? '' : '!';
    });
    return rest === '';
  }
  querySelectorAll(sel) {
    const ketten = sel.split(',').map((s) => s.trim().split(/\s+/));
    return this.alle().filter((el) => ketten.some((k) => {
      if (!el.passt(k[k.length - 1])) return false;
      let i = k.length - 2;
      for (let p = el.parent; p && i >= 0; p = p.parent) if (p.passt(k[i])) i--;
      return i < 0;
    }));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { for (let p = this; p; p = p.parent) if (p.passt(sel)) return p; return null; }
}

class Bild extends Element {}
const neuesElement = (tag) => (tag === 'img' ? new Bild(tag) : new Element(tag));

function lies(html, wurzel) {
  let hier = wurzel;
  const re = /<!--[\s\S]*?-->|<\/([\w-]+)>|<([\w-]+)((?:\s+[\w-]+(?:\s*=\s*(?:"[^"]*"|[^\s">]+))?)*)\s*\/?>|[^<]+|</g;
  for (const [ganz, zu, auf, attribute] of html.matchAll(re)) {
    if (ganz.startsWith('<!--')) continue;
    if (zu) {
      for (let p = hier; p !== wurzel; p = p.parent) if (p.tag === zu) { hier = p.parent; break; }
    } else if (auf) {
      const el = hier.appendChild(neuesElement(auf));
      for (const [, n, a, b] of attribute.matchAll(/([\w-]+)(?:\s*=\s*(?:"([^"]*)"|([^\s">]+)))?/g)) {
        el.setAttribute(n, entwerte(a ?? b ?? ''));
      }
      if (!LEER.has(auf)) hier = el;
    } else hier.appendChild(new Text(entwerte(ganz)));
  }
}

const seite = new Element('html');
seite.activeElement = seite;
seite.innerHTML = fs.readFileSync(path.join(STATIC, 'index.html'), 'utf8');
seite.documentElement = seite;
seite.body = seite;
seite.createElement = neuesElement;

// Die Zeit steht still. Sie vergeht nur, wenn der Test es mit vergeht() sagt.
const uhr = { nr: 0, jetzt: 0, wartend: new Map() };
const antworten = {};       // 'pfad' -> Wert oder Funktion(koerper) -> Wert
const anfragen = [];
class Fehler { constructor(status, daten) { this.status = status; this.daten = daten; } }

const speicher = { 'kbweb.guild': '1' };
const welt = {
  document: seite, console, Event: Ereignis, URL,
  localStorage: { getItem: (k) => speicher[k] ?? null, setItem: (k, v) => { speicher[k] = v; } },
  location: { hash: '', reload() {} },
  addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }),
  scrollTo() {}, scrollY: 0, getSelection: () => '', HTMLImageElement: Bild,
  setTimeout: (f, ms = 0) => { uhr.wartend.set(++uhr.nr, { f, am: uhr.jetzt + ms }); return uhr.nr; },
  clearTimeout: (n) => uhr.wartend.delete(n),
  setInterval: () => { throw new Error('setInterval kennt die Nachbildung nicht'); },
  fetch: async (adresse, o = {}) => {
    const pfad = adresse.split('?')[0];
    const json = o.body ? JSON.parse(o.body) : null;
    anfragen.push({ pfad, json });
    let a = antworten[pfad];
    if (typeof a === 'function') a = await a(json, adresse);
    if (a === undefined) a = new Fehler(404, { detail: `nicht vorgesehen: ${pfad}` });
    const status = a instanceof Fehler ? a.status : 200;
    const text = JSON.stringify(a instanceof Fehler ? a.daten : a);
    return { status, ok: status < 400, text: async () => text };
  },
};
welt.window = welt;
vm.createContext(welt);

const js = (code) => vm.runInContext(code, welt);
const $ = (sel) => seite.querySelector(sel);
const $$ = (sel) => seite.querySelectorAll(sel);
const ruhe = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setImmediate(r)); };
const klick = async (sel) => { $(sel).click(); await ruhe(); };
const knopf = async (wo, text) => {
  const b = $$(`${wo} button`).filter((x) => x.textContent === text).pop();
  if (!b) throw new Error(`Knopf fehlt: ${text}`);
  b.click(); await ruhe();
};
const vergeht = async (ms) => {
  const ende = uhr.jetzt + ms;
  for (;;) {
    const [nr, t] = [...uhr.wartend].filter(([, x]) => x.am <= ende).sort((a, b) => a[1].am - b[1].am)[0] || [];
    if (!t) break;
    uhr.wartend.delete(nr);
    uhr.jetzt = t.am;
    t.f(); await ruhe();
  }
  uhr.jetzt = ende;
};
const wartezeitVorbei = () => vergeht(200);     // so lange wartet die Namenssuche auf den naechsten Buchstaben
const takt = () => vergeht(2500);               // so oft fragt die Seite nach einem laufenden Auftrag
const meldungen = () => $$('.toast .t-main').map((x) => x.textContent);
const zeige = async (tab) => { js(`STATE.tab = '${tab}'`); await js(`zeichne('${tab}')`); await ruhe(); };
const gesendet = (teil) => anfragen.filter((a) => a.json && a.pfad.startsWith(teil));
const ergebnis = (d) => process.stdout.write(JSON.stringify(d));

(async () => {
  antworten['/api/auth/status'] = { password_configured: true, authenticated: false, tier_label: 'Heimnetz', may_critical: true };
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'app.js'), 'utf8'), welt, { filename: 'app.js' });
  await ruhe();
  await ablauf();
})().catch((e) => { console.error(e); process.exitCode = 1; });

"""


@unittest.skipUnless(NODE, "Node fehlt - ohne Node lässt sich app.js nicht ausführen.")
class OberflaecheTest(unittest.TestCase):
    maxDiff = None

    def fuehre_aus(self, ablauf: str):
        lauf = subprocess.run(
            [NODE, "-", str(STATIC)],
            input=f"{GERUEST}\nasync function ablauf() {{\n{ablauf}\n}}\n",
            capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        self.assertTrue(lauf.stdout, f"Der Ablauf lieferte nichts: {lauf.stderr}")
        return json.loads(lauf.stdout)


class AnmeldungTest(OberflaecheTest):
    def test_falsches_passwort_wird_so_gemeldet(self):
        d = self.fuehre_aus(r"""
          antworten['/api/auth/password'] = new Fehler(401, { detail: 'Falsches Passwort.' });
          $('#gatePassword').value = 'x';
          $('#gateForm').dispatchEvent(new Ereignis('submit'));
          await ruhe();
          ergebnis({ text: $('#gateError').textContent, zu: $('#gateError').hidden });
        """)
        self.assertEqual(d, {"text": "Falsches Passwort.", "zu": False})

    def test_abgelaufene_sitzung_fuehrt_weiter_zur_anmeldung(self):
        d = self.fuehre_aus(r"""
          $('#gate').hidden = true;
          antworten['/api/overview'] = new Fehler(401, { detail: 'Bitte anmelden.' });
          const text = await js("api('/api/overview').catch((e) => e.message)");
          ergebnis({ text, anmeldung: !$('#gate').hidden });
        """)
        self.assertEqual(d, {"text": "Die Sitzung ist abgelaufen. Bitte neu anmelden.",
                             "anmeldung": True})


class RueckgaengigTest(OberflaecheTest):
    """Der nachgeahmte Server bucht wie web/app/actions.py: nie unter null."""

    SERVER = r"""
      const bestand = {};
      const buche = (schluessel, menge, weg) => {
        const vorher = bestand[schluessel] || 0;
        const gebucht = weg ? Math.min(menge, vorher) : menge;
        bestand[schluessel] = vorher + (weg ? -gebucht : gebucht);
        return { vorher, nachher: bestand[schluessel], gewuenscht: menge, gebucht };
      };
      const karte = (user_id, name, menge, weg) => (
        { user_id, karte: name, ...buche(`${user_id}/${name}`, menge, weg) });
      antworten['/api/players'] = { namen: {}, top_karten: [], top_dust: [], top_units: [] };
      antworten['/api/cards'] = { karten: [
        { name: 'Thor', seltenheit: 'epic', angriffe: [] }, { name: 'Hulk', seltenheit: 'epic', angriffe: [] }] };
      antworten['/api/actions/currency'] = (b) => (b.user_id === '666'
        ? new Fehler(400, { error: 'Person unbekannt.' })
        : { waehrung: 'Infinitydust', user_id: b.user_id, ...buche(b.user_id, b.amount, b.remove) });
      antworten['/api/actions/card'] = (b) => karte(b.user_id, b.card_name, b.amount, b.remove);
      antworten['/api/actions/rarity-group'] = (b) => ({ seltenheit: 'epic', karten: 2,
        einzeln: ['Thor', 'Hulk'].map((n) => karte(b.user_id, n, 1, b.remove)) });
      const waehle = (...ids) => {
        $('#aktListe').value = ids.join('\n');
        return klick('#aktListeUebernehmen');
      };
      await zeige('spieler');
    """

    def test_wegnehmen_bucht_nur_das_abgezogene_zurueck(self):
        d = self.fuehre_aus(self.SERVER + r"""
          bestand['11'] = 100; bestand['22'] = 5000; bestand['33'] = 0;
          await waehle('11', '22', '33', '666');
          $('#aktMenge').value = '1000';
          await klick('#aktNehmen');
          await knopf('#modalFoot', 'Ja, wegnehmen');
          const danach = { ...bestand };
          anfragen.length = 0;
          await knopf('#toasts', 'Rückgängig');
          ergebnis({ danach, bestand, meldungen: meldungen(),
            zurueck: gesendet('/api/actions/').map((a) => [a.json.user_id, a.json.amount, a.json.remove]) });
        """)
        self.assertEqual(d["danach"], {"11": 0, "22": 4000, "33": 0})
        self.assertEqual(d["zurueck"], [["11", 100, False], ["22", 1000, False]])
        self.assertEqual(d["bestand"], {"11": 100, "22": 5000, "33": 0})
        self.assertIn("Zurückgenommen (2).", d["meldungen"])

    def test_seltenheit_gibt_nur_die_weggenommenen_karten_zurueck(self):
        d = self.fuehre_aus(self.SERVER + r"""
          bestand['11/Thor'] = 2; bestand['11/Hulk'] = 0;
          await waehle('11');
          $('#aktWas').value = 'gruppe';
          await klick('#aktNehmen');
          await knopf('#modalFoot', 'Ja, wegnehmen');
          const text = meldungen()[0];
          await knopf('#toasts', 'Rückgängig');
          ergebnis({ bestand, text });
        """)
        self.assertEqual(d["bestand"], {"11/Thor": 2, "11/Hulk": 0})
        self.assertEqual(d["text"], "1 Karte entfernt.")

    def test_ohne_buchung_gibt_es_kein_rueckgaengig(self):
        d = self.fuehre_aus(self.SERVER + r"""
          await waehle('11');
          await klick('#aktNehmen');
          await knopf('#modalFoot', 'Ja, wegnehmen');
          ergebnis({ meldungen: meldungen().length, knoepfe: $$('#toasts button').length });
        """)
        self.assertEqual(d, {"meldungen": 1, "knoepfe": 0})

    def test_unvollstaendiges_zuruecknehmen_wird_gesagt(self):
        """Gegeben, inzwischen teils ausgegeben: Dann fehlt beim Zurücknehmen etwas."""
        d = self.fuehre_aus(self.SERVER + r"""
          await waehle('11', '22');
          $('#aktMenge').value = '50';
          await klick('#aktGeben');
          await knopf('#modalFoot', 'Ja, geben');
          bestand['11'] = 20;
          await knopf('#toasts', 'Rückgängig');
          ergebnis({ bestand, meldungen: meldungen() });
        """)
        self.assertEqual(d["bestand"], {"11": 0, "22": 0})
        self.assertTrue(any(m.startswith("Nur bei 1 von 2 vollständig zurückgenommen")
                            for m in d["meldungen"]), d["meldungen"])


class NamenslisteTest(OberflaecheTest):
    SERVER = r"""
      antworten['/api/players'] = { namen: {}, top_karten: [], top_dust: [], top_units: [] };
      antworten['/api/cards'] = { karten: [] };
      const zweiMax = { treffer: [{ id: '111', name: 'Max' }, { id: '222', name: 'Max' }] };
      antworten['/api/names/search'] = zweiMax;
      await zeige('spieler');
      const tippe = (sel, text) => {
        $(sel).value = text; $(sel).dispatchEvent(new Ereignis('input', { bubbles: true }));
      };
      const waehleZweiten = async (sel) => {
        const zeile = $$(`${sel}-liste [data-i]`)[1];
        zeile.dispatchEvent(new Ereignis('mousedown', { bubbles: true }));
        await ruhe();
      };
    """

    def test_auswahl_behaelt_die_id_und_schliesst_die_liste(self):
        d = self.fuehre_aus(self.SERVER + r"""
          tippe('#spSuche', 'Max');
          await wartezeitVorbei();
          const offen = !$('#spSuche-liste').hidden;
          await waehleZweiten('#spSuche');
          await wartezeitVorbei();
          const wert = js("personWert($('#spSuche'))");
          const zu = $('#spSuche-liste').hidden;
          tippe('#spSuche', 'Moritz');
          ergebnis({ offen, wert, zu, neuGetippt: js("personWert($('#spSuche'))") });
        """)
        self.assertEqual(d, {"offen": True, "wert": "222", "zu": True, "neuGetippt": "Moritz"})

    def test_dieselbe_person_wird_nur_einmal_gebucht(self):
        d = self.fuehre_aus(self.SERVER + r"""
          tippe('#aktUser', 'Max');
          await wartezeitVorbei();
          await waehleZweiten('#aktUser');
          $('#aktListe').value = '222';
          await klick('#aktListeUebernehmen');
          await klick('#aktGeben');
          antworten['/api/actions/currency'] = (b) => ({ user_id: b.user_id, gebucht: 1 });
          await knopf('#modalFoot', 'Ja, geben');
          ergebnis(gesendet('/api/actions/').map((a) => a.json.user_id));
        """)
        self.assertEqual(d, ["222"])

    def test_verspaetete_suche_oeffnet_die_liste_nicht_wieder(self):
        d = self.fuehre_aus(self.SERVER + r"""
          tippe('#spSuche', 'Ma');
          await wartezeitVorbei();
          let antworte;
          antworten['/api/names/search'] = () => new Promise((r) => { antworte = r; });
          tippe('#spSuche', 'Max');
          await wartezeitVorbei();
          await waehleZweiten('#spSuche');
          antworte(zweiMax);
          await ruhe();
          ergebnis({ zu: $('#spSuche-liste').hidden, wert: js("personWert($('#spSuche'))") });
        """)
        self.assertEqual(d, {"zu": True, "wert": "222"})


KARTENEDITOR = r"""
  const oeffneKarte = async (farben) => {
    antworten['/api/cards'] = { karten: [{ name: 'Thor', seltenheit: 'epic', hp: 100, varianten: [],
      angriffe: farben.map((f, i) => ({ name: `A${i}`, schaden: 5, knopf: f, standard: i === 0, wirkungen: [] })) }] };
    antworten['/api/karten/aenderungen'] = { aenderungen: {} };
    antworten['/api/jobs'] = { laufend };
    antworten['/api/karten/Thor/testlaeufe'] = () => ({ laeufe });
    antworten['/api/karten/aendern'] = { ok: true };
    js("STATE.offeneKarte = 'Thor'");
    await zeige('karten');
  };
  let laeufe = [];
  let laufend = [];
"""


class KnopffarbenTest(OberflaecheTest):
    FARBEN = {
        "red": "red", "rot": "red", "danger": "red",
        "blue": "blue", "blau": "blue", "primary": "blue", "blurple": "blue",
        "green": "green", "gruen": "green", "grün": "green", "success": "green",
        "grey": "grey", "gray": "grey", "grau": "grey", "secondary": "grey",
    }

    def test_jede_erlaubte_schreibweise_ist_bedacht(self):
        self.assertEqual(ALLOWED_BUTTON_STYLES - set(self.FARBEN), set())

    def test_speichern_ohne_eingabe_laesst_die_farbe_wie_sie_war(self):
        d = self.fuehre_aus(KARTENEDITOR + f"""
          await oeffneKarte({json.dumps(list(self.FARBEN))});
          const gezeigt = $$('[data-a="button_style"]').map((s) => s.value);
          await klick('#kSpeichern');
          ergebnis({{ gezeigt, gespeichert:
            gesendet('/api/karten/aendern')[0].json.aenderungen.attacks.map((a) => a.button_style) }});
        """)
        self.assertEqual(d["gezeigt"], list(self.FARBEN.values()))
        self.assertEqual(d["gespeichert"], list(self.FARBEN))

    def test_neu_gewaehlte_farbe_wird_gespeichert(self):
        d = self.fuehre_aus(KARTENEDITOR + r"""
          await oeffneKarte(['red', 'primary']);
          const [a, b] = $$('[data-a="button_style"]');
          const auswahl = a.querySelectorAll('option').map((o) => [o.value, o.textContent]);
          a.value = auswahl[1][0]; b.value = 'green';
          await klick('#kSpeichern');
          ergebnis({ auswahl, gespeichert:
            gesendet('/api/karten/aendern')[0].json.aenderungen.attacks.map((x) => x.button_style) });
        """)
        self.assertEqual(d["auswahl"], [["red", "Rot"], ["blue", "Blau"],
                                        ["green", "Grün"], ["grey", "Grau"]])
        self.assertEqual(d["gespeichert"], ["blue", "green"])
        self.assertLessEqual(set(d["gespeichert"]), ALLOWED_BUTTON_STYLES)

    def test_vorschau_zeigt_die_farbe_auch_bei_anderer_schreibweise(self):
        d = self.fuehre_aus(KARTENEDITOR + r"""
          await oeffneKarte(['primary', 'blue']);
          await klick('#kVorschau');
          ergebnis($$('.dv-knopf').map((x) => x.className.split(' ')[1]));
        """)
        self.assertEqual(d, ["dv-blue", "dv-blue"])
        self.assertIn(".dv-blue", (STATIC / "style.css").read_text(encoding="utf-8"))


class TestlaufTest(OberflaecheTest):
    # Beim Oeffnen der Karte laeuft schon ein Testlauf, die Seite verfolgt ihn von selbst.
    LAEUFT_SCHON = KARTENEDITOR + r"""
      laufend = [{ id: 7, status: 'running', kind: 'cards.testlauf', kind_label: 'Testlauf', payload: { karte: 'Thor' } }];
      antworten['/api/jobs/7'] = laufend[0];
      js("letzterBrauchbarerLauf = (l) => l[0]");
      await oeffneKarte(['red']);
      const fertig = () => {
        laeufe = [{ id: 3, status: 'failed', error: 'neues Ergebnis', ergebnis: null }];
        antworten['/api/jobs/7'] = { ...laufend[0], status: 'done' };
      };
    """

    def test_fertiger_testlauf_laesst_eingaben_stehen(self):
        d = self.fuehre_aus(self.LAEUFT_SCHON + r"""
          $('[data-feld="hp"]').value = '777';
          $('[data-a="damage"]').value = '42';
          fertig();
          await takt();
          ergebnis({ hp: $('[data-feld="hp"]').value, schaden: $('[data-a="damage"]').value,
            ergebnis: $('#tlErgebnis').textContent.includes('neues Ergebnis') });
        """)
        self.assertEqual(d, {"hp": "777", "schaden": "42", "ergebnis": True})

    def test_ergebnis_kommt_erst_an_wenn_die_karte_schon_zu_ist(self):
        d = self.fuehre_aus(self.LAEUFT_SCHON + r"""
          fertig();
          let antworte;
          antworten['/api/karten/Thor/testlaeufe'] = () => new Promise((r) => { antworte = r; });
          await takt();
          await klick('#kZurueck');
          antworte({ laeufe });
          await ruhe();
          ergebnis({ liste: Boolean($('#kListe')), meldungen: meldungen() });
        """)
        self.assertEqual(d, {"liste": True, "meldungen": ["Testlauf: fertig."]})

    def test_lauf_einer_anderen_karte_aendert_nichts(self):
        d = self.fuehre_aus(KARTENEDITOR + r"""
          await oeffneKarte(['red']);
          $('[data-feld="hp"]').value = '777';
          antworten['/api/jobs/7'] = { id: 7, status: 'done', kind: 'cards.testlauf', payload: { karte: 'Hulk' } };
          anfragen.length = 0;
          js("beobachteAuftrag(7, $('#tlStatus'), () => ladeTestlauf('Hulk'))");
          await ruhe();
          ergebnis({ hp: $('[data-feld="hp"]').value, anfragen: anfragen.map((a) => a.pfad) });
        """)
        self.assertEqual(d, {"hp": "777", "anfragen": ["/api/jobs/7"]})

    def test_beurteilung_der_ki_laesst_eingaben_stehen(self):
        d = self.fuehre_aus(KARTENEDITOR + r"""
          js("letzterBrauchbarerLauf = (l) => l[0]; durchgaengeVon = () => []");
          laeufe = [{ id: 3, status: 'done', ergebnis: {} }];
          await oeffneKarte(['red']);
          $('[data-feld="hp"]').value = '777';
          antworten['/api/karten/testlaeufe/3/beurteilen'] = () => { laeufe[0].ki_text = 'Zu stark.'; return {}; };
          await klick('[data-beurteilen]');
          ergebnis({ hp: $('[data-feld="hp"]').value,
            text: $('#tlErgebnis').textContent.includes('Zu stark.') });
        """)
        self.assertEqual(d, {"hp": "777", "text": True})


class BilderTest(OberflaecheTest):
    """Bilder, die nicht laden. In den Vorschauen kann gleich eine andere Adresse stehen."""

    KARTE = r"""
      antworten['/api/cards'] = { karten: [{ name: 'Thor', seltenheit: 'epic', hp: 100, varianten: [],
        angriffe: [], bild: 'https://i.imgur.com/1.png', bild_2: 'https://i.imgur.com/2.png' }] };
      antworten['/api/karten/aenderungen'] = { aenderungen: {} };
      antworten['/api/jobs'] = { laufend: [] };
      antworten['/api/karten/Thor/testlaeufe'] = { laeufe: [] };
      js("STATE.offeneKarte = 'Thor'");
      await zeige('karten');
      const laedtNicht = (sel) => $(sel).dispatchEvent(new Ereignis('error'));
    """

    def test_halb_getippte_adresse_entfernt_die_design_vorschau_nicht(self):
        d = self.fuehre_aus(self.KARTE + r"""
          const tippe = (text) => {
            const feld = $('[data-feld="bild_3"]');
            feld.value = text; feld.dispatchEvent(new Ereignis('input', { bubbles: true }));
          };
          const bild = '[data-design-bild="3"]';
          tippe('https://i.imgur.com/3');
          laedtNicht(bild);
          const kaputt = $(bild).hidden;
          tippe('https://i.imgur.com/3.png');
          ergebnis({ kaputt, wiederDa: !$(bild).hidden, adresse: $(bild).src });
        """)
        self.assertEqual(d, {"kaputt": True, "wiederDa": True, "adresse": "https://i.imgur.com/3.png"})

    def test_design_2_erscheint_auch_wenn_design_1_nicht_laedt(self):
        d = self.fuehre_aus(self.KARTE + r"""
          await klick('#kVorschau');
          laedtNicht('.dv-bild');
          const kaputt = $('.dv-bild').hidden;
          await knopf('#modalBody', 'Design 2');
          ergebnis({ kaputt, wiederDa: !$('.dv-bild').hidden, adresse: $('.dv-bild').src });
        """)
        self.assertEqual(d, {"kaputt": True, "wiederDa": True, "adresse": "https://i.imgur.com/2.png"})

    def test_sonst_steht_dort_das_ersatzzeichen(self):
        d = self.fuehre_aus(self.KARTE + r"""
          laedtNicht('.karte-bild');
          ergebnis({ zeichen: $('.karte-ohne-bild').textContent, bilder: $$('img.karte-bild').length });
        """)
        self.assertEqual(d, {"zeichen": "🃏", "bilder": 0})


class RollenauftragTest(OberflaecheTest):
    SERVER = r"""
      antworten['/api/discord/1/roles'] = { bot_may_manage_roles: true, bot_top_position: 5,
        roles: [{ id: '9', name: 'Mod', manageable: true }] };
      antworten['/api/discord/1/members'] = { mitglieder: [{ user: { id: '222', username: 'Max' } }] };
      antworten['/api/roles/1/history'] = { verlauf: [] };
      const plan = { trockenlauf: false, vorschau: [], zusammenfassung:
        { aenderungen: 1, mitglieder: 1, rollen: 1, abgelehnte_rollen: [] } };
      antworten['/api/roles/apply'] = (b) => (b.dry_run ? plan : { ...plan, auftrag: { id: 7 } });
      const auftrag = { id: 7, kind: 'role.apply', kind_label: 'Rollen vergeben oder entziehen' };
      antworten['/api/jobs/7'] = { ...auftrag, status: 'running' };
      const hake = (sel) => {
        $(sel).checked = true; $(sel).dispatchEvent(new Ereignis('change', { bubbles: true }));
      };
      const vergib = async () => {
        await zeige('rollen');
        hake('.mPick'); hake('.rPick');
        await klick('#rLos');
        await knopf('#modalFoot', 'Ja, ausführen');
      };
      const fragen = () => anfragen.filter((a) => a.pfad === '/api/jobs/7').length;
      const stand = async () => {
        const jetzt = { meldungen: meldungen(),
          bereich: $('.tab[data-tab="rollen"]').textContent.replace(/\s+/g, ' ') };
        const bisher = fragen();
        await vergeht(30000);
        return { ...jetzt, fragtWeiter: fragen() > bisher };
      };
    """

    def test_fehlgeschlagener_auftrag_wird_gezeigt_und_beendet(self):
        d = self.fuehre_aus(self.SERVER + r"""
          await vergib();
          const vorher = await stand();
          antworten['/api/jobs/7'] = { ...auftrag, status: 'failed', error: 'Dem Bot fehlt das Recht.' };
          await takt();
          ergebnis({ vorher, nachher: await stand() });
        """)
        self.assertTrue(d["vorher"]["fragtWeiter"])
        self.assertIn("läuft", d["vorher"]["bereich"])
        self.assertFalse(d["nachher"]["fragtWeiter"])
        self.assertIn("Dem Bot fehlt das Recht.", d["nachher"]["bereich"])
        self.assertTrue(any("Dem Bot fehlt das Recht." in m for m in d["nachher"]["meldungen"]))

    def test_einzelne_ablehnungen_stehen_mit_grund_da(self):
        d = self.fuehre_aus(self.SERVER + r"""
          antworten['/api/jobs/7'] = { ...auftrag, status: 'done', result: { gesetzt: [],
            nicht_erlaubt: [{ user_id: '222', name: 'Max', role_id: '9', grund: 'Steht zu hoch.' }],
            fehlgeschlagen: [{ user_id: '333', role_id: '9', grund: 'Discord meldet: 500' }] } };
          await vergib();
          ergebnis(await stand());
        """)
        self.assertFalse(d["fragtWeiter"])
        self.assertIn("Nicht geklappt (2):", d["bereich"])
        self.assertIn("Max, Rolle Mod: Steht zu hoch.", d["bereich"])
        self.assertIn("333, Rolle Mod: Discord meldet: 500", d["bereich"])
        self.assertEqual(d["meldungen"], ["Nicht alles hat geklappt (2): Steht zu hoch."])

    def test_abfrage_endet_auch_ohne_anzeigefeld(self):
        d = self.fuehre_aus(self.SERVER + r"""
          js('beobachteAuftrag(7)');
          await vergeht(30000);
          const nieDa = fragen();
          await vergib();
          const da = fragen();
          await zeige('rollen');              // zeichnet neu, das Feld von eben gibt es nicht mehr
          const s = await stand();
          ergebnis({ nieDa, da, fragtWeiter: s.fragtWeiter, meldungen: s.meldungen });
        """)
        self.assertEqual(d, {"nieDa": 0, "da": 1, "fragtWeiter": False, "meldungen": []})

    def test_modus_direkt_zeigt_was_nicht_geklappt_hat(self):
        """Ohne Auftrag sagt nur diese Antwort, ob Discord zugestimmt hat. Vorher stand immer „Ausgeführt.“"""
        d = self.fuehre_aus(self.SERVER + r"""
          antworten['/api/roles/apply'] = (b) => (b.dry_run ? plan : { ...plan, ausgefuehrt: 0,
            fehlgeschlagen: [{ user_id: '222', role_id: '9', grund: 'Dem Bot fehlt das Recht.' }] });
          await vergib();
          ergebnis({ ...await stand(), art: $('#rErgebnis .notice').className });
        """)
        self.assertIn("0 von 1 Änderung bei 1 Mitglied und 1 Rolle.", d["bereich"])
        self.assertIn("Rolle Mod: Dem Bot fehlt das Recht.", d["bereich"])
        self.assertIn("warn", d["art"])
        self.assertEqual(d["meldungen"], ["Nicht alles hat geklappt (1): Dem Bot fehlt das Recht."])

    def test_modus_direkt_ohne_fehler(self):
        d = self.fuehre_aus(self.SERVER + r"""
          antworten['/api/roles/apply'] = (b) => (b.dry_run ? plan : { ...plan, ausgefuehrt: 1, fehlgeschlagen: [] });
          await vergib();
          ergebnis({ ...await stand(), art: $('#rErgebnis .notice').className });
        """)
        self.assertIn("1 von 1 Änderung bei 1 Mitglied und 1 Rolle.", d["bereich"])
        self.assertNotIn("Nicht geklappt", d["bereich"])
        self.assertIn("ok", d["art"])
        self.assertEqual(d["meldungen"], [])

    def test_nicht_abrufbarer_auftrag_endet_mit_meldung(self):
        d = self.fuehre_aus(self.SERVER + r"""
          antworten['/api/jobs/7'] = new Fehler(404, { detail: 'Diesen Auftrag gibt es nicht.' });
          await vergib();
          await vergeht(20000);               // erst nach fuenf vergeblichen Versuchen
          ergebnis(await stand());
        """)
        self.assertIn("lässt sich gerade nicht abrufen (Diesen Auftrag gibt es nicht.)", d["bereich"])
        self.assertFalse(d["fragtWeiter"])

    def test_kurzer_aussetzer_beendet_die_abfrage_nicht(self):
        d = self.fuehre_aus(self.SERVER + r"""
          antworten['/api/jobs/7'] = new Fehler(502, null);
          await vergib();
          antworten['/api/jobs/7'] = { ...auftrag, status: 'done', result: {} };
          await vergeht(5000);
          ergebnis(await stand());
        """)
        self.assertEqual(d["meldungen"], ["Rollen vergeben oder entziehen: fertig."])
        self.assertFalse(d["fragtWeiter"])


class KleinigkeitenTest(OberflaecheTest):
    def test_rueckfrage_ohne_vorschau_zeigt_kein_undefined(self):
        d = self.fuehre_aus(r"""
          js("bestaetige({ titel: 'Endgültig löschen?', warnung: 'Weg ist weg.' })");
          await ruhe();
          ergebnis($('#modalBody').textContent.trim());
        """)
        self.assertEqual(d, "Weg ist weg.")

    def test_styles_stehen_in_der_vorschlagsliste(self):
        d = self.fuehre_aus(r"""
          antworten['/api/players'] = { spieler: [], namen: {} };
          antworten['/api/cards'] = { karten: [
            { name: 'Iron-Man', seltenheit: 'Selten', varianten: [
              { name: 'Standard_Iron-Man', anzeige: 'Standard', nur_admin: false },
              { name: 'Alpha_Iron-Man', anzeige: 'Alpha', nur_admin: true }] },
            { name: 'Hulk', seltenheit: '', varianten: [] }] };
          await zeige('spieler');
          ergebnis(js('STATE.quellen.karte'));
        """)
        self.assertEqual([k["name"] for k in d], ["Iron-Man", "Standard_Iron-Man", "Alpha_Iron-Man", "Hulk"])
        self.assertEqual(d[2]["unter"], "nur über Admins")


class AufraeumenTest(OberflaecheTest):
    def test_knopf_nennt_die_anzahl_und_laesst_sich_zuruecknehmen(self):
        d = self.fuehre_aus(r"""
          antworten['/api/betrieb'] = { zahlen: {}, aufraeumbar: { sitzungen: 2, threads: 1, timer: 0 }, namen: {},
            sitzungen: [], threads: [], timer: [], handelsposten: [], kampfanfragen: [], einladungen: [] };
          antworten['/api/betrieb/aufraeumen'] = { entfernt: 1, papierkorb_id: 4 };
          antworten['/api/papierkorb/4/zurueckholen'] = { gesamt: 1, fehler: [] };
          await zeige('betrieb');
          const knoepfe = $$('[data-aufraeumen]').map((b) => [b.textContent, b.disabled]);
          await klick('[data-aufraeumen="threads"]');
          await knopf('#modalFoot', 'Ja, aufräumen');
          const text = meldungen();
          await knopf('#toasts', 'Rückgängig');
          ergebnis({ knoepfe, text, geraeumt: gesendet('/api/betrieb/aufraeumen').map((a) => a.json),
            zurueck: anfragen.filter((a) => a.pfad.endsWith('/zurueckholen')).length });
        """)
        self.assertEqual(d["knoepfe"], [["2 Sitzungen aufräumen", False], ["1 Thread aufräumen", False],
                                        ["Timer: nichts zu tun", True]])
        self.assertEqual(d["text"], ["1 Eintrag aufgeräumt."])
        self.assertEqual(d["geraeumt"], [{"was": "threads"}])
        self.assertEqual(d["zurueck"], 1)


class KanalFreigabenTest(OberflaecheTest):
    SERVER = r"""
      const frei = new Set();
      antworten['/api/discord/1/channels'] = { kanaele: [{ id: '5', name: 'spiel' }, { id: '6', name: 'chat' }] };
      antworten['/api/guild-settings'] = () => ({ bot: {}, server: [{ guild_id: '1', erlaubte_kanaele: [...frei] }] });
      antworten['/api/papierkorb'] = { eintraege: [], aufbewahrung_tage: 30 };
      antworten['/api/audit'] = { eintraege: [] };
      antworten['/api/datenbank/pruefen'] = { in_ordnung: true, tabellen: 1, groesse: 1 };
      antworten['/api/actions/channel'] = (b) => { frei[b.allow ? 'add' : 'delete'](b.channel_id); return {}; };
      const schalte = async (id) => {
        const box = $(`.kPick[value="${id}"]`);
        box.checked = !box.checked;
        box.dispatchEvent(new Ereignis('change', { bubbles: true }));
        await ruhe();
      };
      const haken = (id) => $(`.kPick[value="${id}"]`).checked;
    """

    def test_ohne_freigabe_sagt_die_seite_dass_der_bot_schweigt(self):
        text = self.fuehre_aus(self.SERVER + r"""
          await zeige('steuerung');
          ergebnis($('.tab[data-tab="steuerung"]').textContent.replace(/\s+/g, ' '));
        """)
        self.assertIn("kein Kanal freigegeben, der Bot antwortet auf diesem Server nirgends", text)
        self.assertIn("keine — der Bot antwortet dort nirgends", text)
        self.assertNotIn("in jedem Kanal", text)
        self.assertNotIn("überall", text)

    def test_vor_dem_letzten_kanal_wird_gefragt(self):
        d = self.fuehre_aus(self.SERVER + r"""
          frei.add('5').add('6');
          await zeige('steuerung');
          await schalte('5');
          const vorletzter = { gefragt: !$('#modal').hidden, frei: [...frei] };
          await schalte('6');
          const letzter = { gefragt: !$('#modal').hidden, frei: [...frei], haken: haken('6') };
          await knopf('#modalFoot', 'Abbrechen');
          const nein = { frei: [...frei], haken: haken('6') };
          await schalte('6');
          await knopf('#modalFoot', 'Ja, sperren');
          ergebnis({ vorletzter, letzter, nein, ja: { frei: [...frei], haken: haken('6') } });
        """)
        self.assertEqual(d["vorletzter"], {"gefragt": False, "frei": ["6"]})
        self.assertEqual(d["letzter"], {"gefragt": True, "frei": ["6"], "haken": True})
        self.assertEqual(d["nein"], {"frei": ["6"], "haken": True})
        self.assertEqual(d["ja"], {"frei": [], "haken": False})


if __name__ == "__main__":
    unittest.main()
