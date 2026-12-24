/* ===========================================================================
   Kartenbot Web — Oberfläche

   Aufbau: ganz oben Werkzeuge (Anfragen, Formatierung, Meldungen), darunter
   ein Renderer je Bereich. Jeder Renderer bekommt sein Ziel-Element und baut
   seinen Inhalt selbst — es gibt bewusst kein Gerüst von außen, damit ein
   Bereich nie von einem anderen abhängt.
   =========================================================================== */
'use strict';

/* Die Fassung DIESER Datei. Sie kommt mit der ZIP, die Backend-Version per
   API — stimmen beide nicht überein, wurde nur eines der drei Teile
   aktualisiert. Siehe zeigeVersion() ganz unten.

   Beim Ausliefern mit web/VERSION gleichziehen. */
const OBERFLAECHE_VERSION = '1.5.1';

/* ------------------------------------------------------------- Werkzeuge -- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function num(value) {
  const n = Number(value || 0);
  return n.toLocaleString('de-DE');
}

function dauer(sekunden) {
  if (!sekunden && sekunden !== 0) return '—';
  const s = Math.max(0, Math.floor(sekunden));
  const t = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (t) return `${t} ${t === 1 ? 'Tag' : 'Tagen'}, ${h} Std.`;    // steht immer hinter „seit“
  if (h) return `${h} Std., ${m} Min.`;
  return `${m} Min.`;
}

function bytes(value) {
  const einheiten = ['B', 'KB', 'MB', 'GB'];
  let n = Number(value || 0), i = 0;
  while (n >= 1024 && i < einheiten.length - 1) { n /= 1024; i += 1; }
  return `${n.toLocaleString('de-DE', { maximumFractionDigits: i ? 1 : 0 })} ${einheiten[i]}`;
}

function zeitpunkt(wert) {
  if (!wert) return '—';
  const d = typeof wert === 'number' ? new Date(wert * 1000) : new Date(wert);
  if (Number.isNaN(d.getTime())) return String(wert);
  return d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
}

/* Wie lange etwas her ist. Der genaue Zeitpunkt steht beim Überfahren da. */
function vorWieLange(epoch) {
  if (!epoch) return '—';
  const s = Math.max(0, Math.floor(Date.now() / 1000 - epoch));
  const text = s < 60 ? 'gerade eben'
    : s < 3600 ? `vor ${Math.floor(s / 60)} Min.`
      : s < 86400 ? `vor ${Math.floor(s / 3600)} Std.`
        : s < 172800 ? 'vor 1 Tag' : `vor ${Math.floor(s / 86400)} Tagen`;
  return `<span title="${esc(zeitpunkt(epoch))}">${text}</span>`;
}

/* In die Zwischenablage. Die Seite läuft im Heimnetz ohne https, und dort
   gibt der Browser navigator.clipboard nicht frei - deshalb der zweite Weg. */
async function kopiere(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const feld = document.createElement('textarea');
      feld.value = text;
      feld.style.cssText = 'position:fixed;top:0;opacity:0';
      document.body.appendChild(feld);
      feld.select();
      const ok = document.execCommand('copy');
      feld.remove();
      if (!ok) throw new Error('abgelehnt');
    }
    toast('Kopiert.', 'ok');
  } catch {
    toast('Der Browser lässt das Kopieren hier nicht zu.', 'bad');
  }
}

/** Zentrale Stelle für alle Anfragen ans Backend.
 *  Fehler kommen als verständlicher deutscher Text zurück, nie als Code. */
/* Vor dem Backend steht der WebHafen. Antwortet er selbst, hilft eine
   Fehlernummer niemandem - nur der Hinweis, wo man nachsehen muss. */
function ohneBackend(status) {
  if (status === 502 || status === 504) {
    return 'Das Backend antwortet nicht. Prüfe in Portainer, ob „kartenbot-web“ läuft. '
      + 'Läuft es, stimmt im WebHafen das API-Ziel nicht.';
  }
  if (status === 404 || status === 405) {
    return 'Im WebHafen fehlt bei dieser Website das API-Ziel, also die Adresse des Backends.';
  }
  return '';
}

async function api(pfad, optionen = {}) {
  const einstellungen = { credentials: 'same-origin', headers: {}, ...optionen };
  if (einstellungen.json !== undefined) {
    einstellungen.method = einstellungen.method || 'POST';
    einstellungen.headers['Content-Type'] = 'application/json';
    einstellungen.body = JSON.stringify(einstellungen.json);
    delete einstellungen.json;
  }
  let antwort;
  try {
    antwort = await fetch(pfad, einstellungen);
  } catch (_) {
    throw new Error('Das Backend ist nicht erreichbar. Läuft der Dienst noch?');
  }
  // Beim Anmelden selbst heißt 401 „falsches Passwort" und nicht „abgelaufen".
  if (antwort.status === 401 && !String(pfad).startsWith('/api/auth/')) {
    schliesseDialog();
    zeigeAnmeldung();
    throw new Error('Die Sitzung ist abgelaufen. Bitte neu anmelden.');
  }
  const text = await antwort.text();
  let daten = null;
  try { daten = text ? JSON.parse(text) : null; } catch (_) { daten = null; }
  if (!antwort.ok) {
    // Ohne den Pfad ist "Unerwarteter Fehler (500)" nicht nachvollziehbar -
    // weder für den Benutzer noch für den, der es reparieren soll.
    const wo = String(pfad).split('?')[0];
    const roh = (text || '').trim().slice(0, 160);
    // Das Backend selbst schreibt immer etwas dazu. Eine leere Antwort kommt
    // von davor.
    throw new Error((daten && (daten.error || daten.detail))
      || (!roh && ohneBackend(antwort.status))
      || `Fehler ${antwort.status} bei ${wo}${roh ? ` — ${roh}` : ''}`);
  }
  return daten;
}

/* -------------------------------------------------------------- Meldungen -- */
function toast(text, art = '', aktion = null) {
  const box = document.createElement('div');
  box.className = `toast ${art}`;
  if (art === 'bad') box.setAttribute('role', 'alert');
  box.innerHTML = `<span aria-hidden="true">${art === 'bad' ? '⚠' : art === 'ok' ? '✓' : 'ℹ'}</span>
    <span class="t-main">${esc(text)}</span>`;
  if (aktion) {
    const knopf = document.createElement('button');
    knopf.className = 'undo';
    knopf.textContent = aktion.label;
    knopf.addEventListener('click', () => { box.remove(); aktion.run(); });
    box.appendChild(knopf);
  }
  $('#toasts').appendChild(box);
  setTimeout(() => box.remove(), aktion ? (STATE.undoSekunden * 1000) : 5200);
}

/* Manche Knöpfe brauchen eine Weile. Solange sind sie gesperrt - sonst löst
   ein ungeduldiger zweiter Klick dasselbe noch einmal aus. */
async function gesperrt(knopf, arbeit) {
  if (knopf.disabled) return undefined;
  knopf.disabled = true;
  try { return await arbeit(); } finally { knopf.disabled = false; }
}

function fehler(e) { toast(e && e.message ? e.message : String(e), 'bad'); }

/* ---------------------------------------------------------------- Dialog -- */
let _dialogZu = null;       // was beim Schließen noch zu tun ist
let _dialogVorher = null;   // wohin der Fokus danach zurückkehrt

function dialog({ titel, inhalt, knoepfe = [], breit = false, beimSchliessen = null }) {
  const modal = $('#modal');
  if (modal.hidden) _dialogVorher = document.activeElement;
  _dialogZu = beimSchliessen;
  $('#modalTitle').textContent = titel;
  $('#modalBody').innerHTML = inhalt;
  $('#modalBody').scrollTop = 0;
  const fuss = $('#modalFoot');
  fuss.innerHTML = '';
  knoepfe.forEach((k) => {
    const b = document.createElement('button');
    b.className = `btn ${k.art || ''}`;
    b.textContent = k.label;
    b.addEventListener('click', () => k.run ? k.run(schliesseDialog) : schliesseDialog());
    fuss.appendChild(b);
  });
  $('.modal-box').style.width = breit ? 'min(920px, 100%)' : '';
  modal.hidden = false;
  sperreRollen();
  // Auf dem Handy klappte mit einem Feld sofort die Tastatur auf und
  // verdeckte den halben Dialog.
  const mitMaus = window.matchMedia('(hover: hover)').matches;
  const feld = mitMaus && $('#modalBody input, #modalBody select, #modalBody textarea');
  (feld || $('.modal-box')).focus({ preventScroll: true });
  return modal;
}

function schliesseDialog() {
  if ($('#modal').hidden) return;
  $('#modal').hidden = true;
  sperreRollen();
  const danach = _dialogZu;
  _dialogZu = null;
  if (_dialogVorher && _dialogVorher.isConnected) _dialogVorher.focus({ preventScroll: true });
  if (danach) danach();
}

/* Hinter einem offenen Fenster soll die Seite stehen bleiben. */
function sperreRollen() {
  const offen = !$('#modal').hidden || !$('#palette').hidden
    || $('#sidebar').classList.contains('open');
  document.documentElement.style.overflow = offen ? 'hidden' : '';
}

/* Mit Tab im Fenster bleiben, statt dahinter auf der Seite zu landen. */
function halteFokus(e, rahmen) {
  const ziele = $$('button, input, select, textarea, a[href], summary', rahmen)
    .filter((el) => !el.disabled && el.offsetParent !== null);
  if (!ziele.length) return;
  const [erstes, letztes] = [ziele[0], ziele[ziele.length - 1]];
  const drin = rahmen.contains(document.activeElement);
  if (e.shiftKey && (!drin || document.activeElement === erstes
      || document.activeElement === rahmen)) { e.preventDefault(); letztes.focus(); }
  else if (!e.shiftKey && (!drin || document.activeElement === letztes)) {
    e.preventDefault(); erstes.focus();
  }
}

/* Nach einem Text fragen. Gibt null zurück, wenn abgebrochen wurde. */
function frageText({ titel, beschriftung, knopfText = 'Übernehmen', wert = '' }) {
  return new Promise((aufloesen) => {
    let ergebnis = null;
    const fertig = (zu) => {
      const text = $('#frageText').value.trim();
      if (!text) { $('#frageText').focus(); return; }
      ergebnis = text;
      zu();
    };
    dialog({
      titel,
      inhalt: `<label class="field"><span>${esc(beschriftung)}</span>
        <input id="frageText" value="${esc(wert)}" autocomplete="off"></label>`,
      knoepfe: [
        { label: 'Abbrechen', art: 'ghost' },
        { label: knopfText, art: 'primary', run: fertig },
      ],
      beimSchliessen: () => aufloesen(ergebnis),
    });
    $('#frageText').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); fertig(schliesseDialog); }
    });
  });
}

/** Sicherheitsabfrage mit Vorschau: erst zeigen, was passiert, dann fragen. */
function bestaetige({ titel, vorschau = '', warnung, knopfText = 'Ja, ausführen', gefahr = true }) {
  return new Promise((aufloesen) => {
    // Auch ✕, Esc und ein Klick daneben sind eine Antwort: nein.
    let antwort = false;
    dialog({
      titel,
      inhalt: `${warnung ? `<div class="notice warn">${warnung}</div>` : ''}
        ${vorschau ? `<div ${warnung ? 'style="margin-top:16px"' : ''}>${vorschau}</div>` : ''}`,
      knoepfe: [
        { label: 'Abbrechen', art: 'ghost' },
        { label: knopfText, art: gefahr ? 'danger' : 'primary',
          run: (zu) => { antwort = true; zu(); } },
      ],
      beimSchliessen: () => aufloesen(antwort),
    });
  });
}

/* -------------------------------------------------------------- Zustand -- */
const STATE = {
  tab: 'uebersicht',
  guilds: [],
  guildId: localStorage.getItem('kbweb.guild') || '',
  auth: null,
  undoSekunden: 10,
  auftragLauf: 0,     // zählt hoch, damit immer nur ein Auftrag verfolgt wird
  namen: {},          // Discord-ID -> Name, einmal geholt und dann wiederverwendet
  rollen: {},         // Rollen-ID -> Name, dito
  kanaele: {},        // Kanal-ID -> Name, dito
  quellen: { karte: [], rolle: [], mitglied: [], frei: [] },  // fuer die Auswahlfelder
  kartenAnsicht: localStorage.getItem('kbweb.kartenAnsicht') || 'liste',
  kartenBereich: localStorage.getItem('kbweb.kartenBereich') || 'helden',  // helden | schurken
  zeitraum: '30d',      // Statistik
  offenerSpieler: null, // Discord-ID der aufgeschlagenen Person
  offeneKarte: null,    // Name der gross gezeigten Karte
  offenerSchurke: null, // Name des gross gezeigten Missionsgegners
  kartenFilter: { suche: '', seltenheit: '' },   // bleibt beim Zurückgehen stehen
  schurkenFilter: { op: '', rolle: '', suche: '' },
  kartenHoehe: 0,       // wie weit die Liste gerollt war
  betrieb: { sitzungen: 'offen', threads: 'offen', handel: '' },
  protokoll: { art: 'bot', stufe: '', suche: '', anzahl: 200 },
};

/* ------------------------------------------------------------------ Namen -- */
/* In der Datenbank steht überall nur die ID. Hier wird daraus ein Name, und die
   ID rutscht klein und grau daneben — da stört sie nicht, ist aber ablesbar,
   wenn man sie doch mal braucht. */

function merkeNamen(paare) {
  if (paare) Object.assign(STATE.namen, paare);
}

/* Fehlende Namen nachladen und die Stellen im Text danach still ersetzen. */
async function ladeNamenNach(ids) {
  const offen = [...new Set(ids)].filter((i) => i && !STATE.namen[i]).slice(0, 200);
  if (!offen.length) return;
  try {
    const d = await api('/api/names', { json: { ids: offen } });
    merkeNamen(d.namen);
    // Alles, was schon gezeichnet ist, nachträglich auffrischen.
    $$('.person[data-person]').forEach((el) => {
      const name = STATE.namen[el.dataset.person];
      if (name) el.innerHTML = personInhalt(el.dataset.person, name);
    });
  } catch { /* Ohne Namen bleibt die ID stehen - kein Grund für eine Meldung. */ }
}

/* Einmal pro Server die ganze Mitgliederliste holen und alle Namen merken.
   Danach kennt die Seite jeden Namen, ohne Discord noch einmal zu fragen. */
let _aufgewaermt = null;
async function waermeNamenAuf(erzwingen = false) {
  if (!STATE.guildId) return;
  if (_aufgewaermt === STATE.guildId && !erzwingen) return;
  _aufgewaermt = STATE.guildId;
  try {
    await api(`/api/names/aufwaermen?guild_id=${encodeURIComponent(STATE.guildId)}`,
              { method: 'POST' });
    // Was schon auf dem Bildschirm steht, gleich mit Namen auffrischen.
    const offen = $$('[data-person]').map((el) => el.dataset.person);
    if (offen.length) await ladeNamenNach(offen);
  } catch {
    _aufgewaermt = null;   // beim nächsten Mal neu versuchen
  }
}

/* Im Protokoll stehen technische Schlüssel wie "papierkorb.zurueckgeholt".
   Die bleiben so gespeichert — sonst passte der alte Verlauf nicht mehr dazu.
   Angezeigt wird stattdessen deutscher Text. */
const AKTION_TEXT = {
  'waehrung.gegeben': 'Währung gegeben',
  'waehrung.entfernt': 'Währung weggenommen',
  'karte.gegeben': 'Karte gegeben',
  'karte.entfernt': 'Karte weggenommen',
  'seltenheit.gegeben': 'Seltenheitsgruppe gegeben',
  'seltenheit.entfernt': 'Seltenheitsgruppe weggenommen',
  'kanal.freigegeben': 'Kanal freigegeben',
  'kanal.gesperrt': 'Kanal gesperrt',
  'spieler.geloescht': 'Spielerdaten gelöscht',
  'papierkorb.zurueckgeholt': 'aus dem Papierkorb zurückgeholt',
  'papierkorb.endgueltig_geloescht': 'endgültig gelöscht',
  'datenbank.gesichert': 'Datenbank gesichert',
  'einstellungen.geaendert': 'Einstellungen geändert',
  'besitzer.beansprucht': 'Besitzer eingetragen',
  'besitzer.zurueckgesetzt': 'Besitzer zurückgesetzt',
  'auftrag.abgebrochen': 'Auftrag abgebrochen',
  'login.erfolgreich': 'angemeldet',
  'login.fehlgeschlagen': 'Anmeldung fehlgeschlagen',
  'login.fremdes_konto': 'fremdes Konto abgewiesen',
  'rollen.angewendet': 'Rollen geändert',
  'rollen.gesetzt': 'Rollen vergeben',
  'rollen.entfernt': 'Rollen entzogen',
  'karte.geaendert': 'Karte geändert',
  'karte.zurueckgesetzt': 'Karte zurückgesetzt',
  'testlauf.gestartet': 'Testlauf gestartet',
  'testlauf.beurteilt': 'Testlauf von der KI beurteilt',
  'kikampf.gestartet': 'Kontrollkampf gestartet',
  'gegnerversion.angelegt': 'Gegner-Version angelegt',
  'gegnerversion.geaendert': 'Gegner-Version geändert',
  'gegnerversion.kopiert': 'Gegner-Version kopiert',
  'gegnerversion.geloescht': 'Gegner-Version gelöscht',
  'gegnerversion.aktiviert': 'Gegner-Version ausgewählt',
  'gegnerversion.gelernt': 'Gegner-Version hat gelernt',
  'gegnerversion.verlernt': 'Gelerntes verworfen',
  'funktion.geschaltet': 'Funktion geschaltet',
  'analyse.gestartet': 'Server-Analyse gestartet',
  'sitzung.beendet': 'Sitzung beendet',
  'thread.abgehakt': 'Thread abgehakt',
  'thread.geloescht': 'Thread in Discord gelöscht',
  'betrieb.aufgeraeumt': 'Aufgeräumt',
  'handelsposten.geloescht': 'Angebot gelöscht',
  'schalter.gesetzt': 'Schalter gesetzt',
};

function aktionText(schluessel) {
  // Unbekanntes lieber roh zeigen als verschlucken - dann sieht man wenigstens,
  // dass hier etwas fehlt.
  return AKTION_TEXT[schluessel] || schluessel;
}

/* Dasselbe für die Ereignisse, die der Bot aufzeichnet. */
const EREIGNIS_TEXT = {
  command_used: 'Befehl benutzt',
  attack_used: 'Angriff',
  fight_started: 'Kampf begonnen',
  fight_result: 'Kampf beendet',
  hero_selected: 'Held gewählt',
  mission_wave_started: 'Missionswelle begonnen',
  upgrade_applied: 'Karte verbessert',
  fight_feedback_bug: 'Fehler gemeldet',
  fight_feedback_no_bug: 'Kampf ohne Fehler bestätigt',
  fight_feedback_log_dm: 'Kampfprotokoll zugeschickt',
  fight_feedback_thread_closed: 'Kampf-Thread geschlossen',
  admin_bot_status_changed: 'Bot-Status geändert',
  admin_card_grant: 'Karte vergeben (Admin)',
  admin_card_revoke: 'Karte entzogen (Admin)',
  admin_dust_action: 'Infinitydust gebucht (Admin)',
  admin_stats_export: 'Statistik exportiert (Admin)',
  lifecycle_ready: 'Bot gestartet',
  lifecycle_resumed: 'Verbindung wieder da',
  lifecycle_disconnect: 'Verbindung verloren',
  lifecycle_presence_restored: 'Bot-Status wiederhergestellt',
};
function ereignisText(typ) { return EREIGNIS_TEXT[typ] || typ || '?'; }

const ART_TEXT = { fight_pvp: 'Kampf gegen Mitspieler', fight_bot: 'Kampf gegen den Bot',
                   mission: 'Mission', fight: 'Kampf', challenge: 'Herausforderung' };
function artText(art) { return ART_TEXT[art] || art || '?'; }

const STATUS_TEXT = {
  active: ['läuft', 'ok'], running: ['läuft', 'ok'], pending: ['wartet', 'warn'],
  completed: ['beendet', ''], done: ['fertig', 'ok'], finished: ['beendet', ''],
  accepted: ['angenommen', 'ok'], declined: ['abgelehnt', ''], expired: ['abgelaufen', ''],
  cancelled: ['abgebrochen', 'warn'], failed: ['fehlgeschlagen', 'bad'],
  deleted: ['gelöscht', ''], closed: ['geschlossen', ''], archived: ['archiviert', ''],
};
function statusText(status) { return (STATUS_TEXT[status] || [status || '?'])[0]; }
function statusTag(status) {
  const [text, art] = STATUS_TEXT[status] || [status || '?', ''];
  return `<span class="tag ${art}">${esc(text)}</span>`;
}

/* Servernamen kommen von Discord. Ohne Token bleibt die Nummer stehen. */
function serverName(id) {
  const g = STATE.guilds.find((x) => String(x.id) === String(id));
  return g ? g.name : `Server ${id}`;
}

/* Kanalnamen merken - dieselbe Idee wie bei Rollen. */
function merkeKanaele(kanaele) {
  (kanaele || []).forEach((c) => { if (c && c.id) STATE.kanaele[c.id] = c.name; });
}

function kanalName(id) {
  return STATE.kanaele[id] || id;
}

/* Rollennamen merken, damit im Verlauf nicht nur Nummern stehen. */
function merkeRollen(rollen) {
  (rollen || []).forEach((r) => { if (r && r.id) STATE.rollen[r.id] = r.name; });
}

function rollenName(id) {
  const name = STATE.rollen[id];
  return name
    ? `<strong>${esc(name)}</strong>`
    // Geloeschte Rollen kennt niemand mehr - dann bleibt die Nummer, damit
    // der Eintrag nicht sinnlos wird.
    : `<span class="mono">${esc(id)}</span>`;
}

function personInhalt(id, name) {
  if (!name) return `<span class="p-name mono">${esc(id)}</span>`;
  return `<span class="p-name">${esc(name)}</span><span class="p-id mono">${esc(id)}</span>`;
}

/* Eine Person darstellen: Name groß, ID klein daneben. Ein Klick darauf zeigt
   überall auf der Seite alles zu dieser Person. In Zeilen, die selbst schon
   anklickbar sind, geht das nicht - dafür gibt es `fest`. */
function person(id, { fest = false } = {}) {
  if (!id || id === '0') return '<span class="muted">unbekannt</span>';
  const tag = fest ? 'span' : 'button';
  return `<${tag} class="person" ${fest ? '' : 'type="button" data-spieler'} data-person="${esc(id)}"
    title="${fest ? esc(id) : `Alles zu dieser Person (${esc(id)})`}">${personInhalt(id, STATE.namen[id])}</${tag}>`;
}

/* Personenfeld mit Ausklapp-Pfeil und Vorschlagsliste darunter.

   Ein reines Textfeld zwingt dazu, Namen oder gar IDs auswendig zu wissen.
   Hier steht beim Tippen sofort darunter, wer gemeint sein könnte — und der
   Pfeil rechts zeigt die Liste auch ohne Eingabe, zum Durchschauen.
   Bedienbar auch ohne Maus: Pfeiltasten, Enter, Escape. */
function auswahlFeld(id, platzhalter = 'Name oder ID', quelle = 'person',
                     { filter = false, wert = '', name = '' } = {}) {
  // filter: Das Feld siebt eine Liste direkt darunter. Dort würden die
  // Vorschläge beim Tippen genau das verdecken, was man sehen will - sie
  // kommen deshalb nur über den Pfeil.
  return `<div class="pfeld" data-pfeld data-quelle="${esc(quelle)}" ${filter ? 'data-filter' : ''}>
    <input id="${id}" class="pfeld-eingabe" placeholder="${esc(platzhalter)}"
           value="${esc(wert)}" ${name ? `aria-label="${esc(name)}"` : ''}
           autocomplete="off" role="combobox" aria-expanded="false"
           aria-controls="${id}-liste">
    <button type="button" class="pfeld-pfeil" tabindex="-1"
            aria-label="Liste ausklappen">▾</button>
    <div class="pfeld-liste" id="${id}-liste" role="listbox" hidden></div>
  </div>`;
}

/* Alter Name, damit bestehende Aufrufe weiter gehen. */
function personenFeld(id, platzhalter = 'Name oder ID') {
  return auswahlFeld(id, platzhalter, 'person');
}

/* Woher die Vorschlaege kommen. Personen werden beim Server gesucht, alles
   andere steht schon auf der Seite und wird hier nur gefiltert. */
const QUELLEN = {
  person: async (text) => {
    if (!text) return [];
    const d = await api(`/api/names/search?q=${encodeURIComponent(text)}`);
    merkeNamen(Object.fromEntries(d.treffer.map((t) => [t.id, t.name])));
    return d.treffer;
  },
  karte: (text) => filtere(STATE.quellen.karte, text),
  rolle: (text) => filtere(STATE.quellen.rolle, text),
  mitglied: (text) => filtere(STATE.quellen.mitglied, text),
  frei: (text) => filtere(STATE.quellen.frei, text),
};

/* Ohne Eingabe die ganze Liste - der Pfeil soll ja zum Stoebern taugen. */
function filtere(liste, text) {
  // Eintraege ohne Namen waeren im Feld nur "undefined" - lieber gar nicht
  // anbieten, als etwas Sinnloses anzubieten.
  const alle = (liste || []).filter((e) => e && e.name);
  const k = (text || '').toLowerCase();
  if (!k) return alle.slice(0, 50);
  return alle.filter((e) => `${e.name} ${e.id || ''}`.toLowerCase().includes(k)).slice(0, 50);
}

function setzeQuelle(art, eintraege) {
  STATE.quellen[art] = eintraege || [];
}

function bindeNamensvorschlaege(wurzel) {
  $$('[data-pfeld]', wurzel).forEach((feld) => {
    if (feld.dataset.gebunden) return;        // nicht doppelt binden
    feld.dataset.gebunden = '1';
    const art = feld.dataset.quelle || 'person';
    const eingabe = $('.pfeld-eingabe', feld);
    const pfeil = $('.pfeld-pfeil', feld);
    const liste = $('.pfeld-liste', feld);
    let treffer = [];
    let aktiv = -1;
    let warten = null;
    let anfrage = 0;            // nur die Antwort auf die letzte Eingabe zählt
    let ausgewaehlt = false;    // gerade kommt der Text aus der Liste
    const filter = 'filter' in feld.dataset;

    const zu = () => {
      clearTimeout(warten);
      anfrage += 1;
      liste.hidden = true;
      eingabe.setAttribute('aria-expanded', 'false');
      aktiv = -1;
    };

    const zeichneListe = () => {
      if (!treffer.length) {
        liste.innerHTML = `<div class="pfeld-leer">${art === 'person' && !eingabe.value.trim()
          ? 'Tippe einen Namen, dann erscheinen hier Vorschläge.' : 'Nichts gefunden.'}</div>`;
      } else {
        liste.innerHTML = treffer.map((t, i) => `
          <div class="pfeld-treffer ${i === aktiv ? 'aktiv' : ''}" role="option"
               aria-selected="${i === aktiv}" data-i="${i}">
            <span class="pfeld-name">${esc(t.name)}</span>
            ${t.unter ? `<span class="pfeld-id">${esc(t.unter)}</span>`
                      : t.id ? `<span class="pfeld-id mono">${esc(t.id)}</span>` : ''}
          </div>`).join('');
      }
      liste.hidden = false;
      eingabe.setAttribute('aria-expanded', 'true');
    };

    const waehle = (i) => {
      const t = treffer[i];
      if (!t) return;
      eingabe.value = t.name;
      if (t.id) eingabe.dataset.id = t.id; else delete eingabe.dataset.id;
      if (art === 'person' && t.id) merkeNamen({ [t.id]: t.name });
      zu();
      // Suchfelder filtern eine Liste darunter - die muss jetzt nachziehen.
      // Das eigene Suchen setzt dabei aus: Es würde die gewählte ID wieder
      // löschen und die Liste gleich noch einmal aufklappen.
      ausgewaehlt = true;
      eingabe.dispatchEvent(new Event('input', { bubbles: true }));
      ausgewaehlt = false;
      eingabe.dispatchEvent(new Event('change', { bubbles: true }));
    };

    const suche = async (text) => {
      const meine = ++anfrage;
      try {
        const neu = await QUELLEN[art](text);
        if (meine !== anfrage) return;
        treffer = neu;
        aktiv = -1;
        zeichneListe();
      } catch { if (meine === anfrage) zu(); }
    };

    eingabe.addEventListener('input', () => {
      if (ausgewaehlt) return;
      delete eingabe.dataset.id;
      if (filter) { zu(); return; }
      const text = eingabe.value.trim();
      clearTimeout(warten);
      if (!text && art === 'person') { zu(); return; }
      warten = setTimeout(() => suche(text), art === 'person' ? 180 : 0);
    });

    // Pfeil und Liste nehmen dem Feld den Fokus nicht weg. Sonst schlösse sich
    // die Liste kurz nach dem Aufklappen gleich wieder, und mit der Maus am
    // Rollbalken ebenso.
    [pfeil, liste].forEach((el) => el.addEventListener('mousedown', (e) => e.preventDefault()));

    pfeil.addEventListener('click', (e) => {
      e.preventDefault();       // der Pfeil sitzt in der Beschriftung des Feldes
      if (!liste.hidden) { zu(); return; }
      // Auf dem Handy nur stöbern: Mit dem Fokus käme die Tastatur und
      // verdeckte die Liste.
      if (window.matchMedia('(hover: hover)').matches) eingabe.focus();
      // Im Filterfeld steht oft schon Text. Zum Stöbern soll trotzdem alles da sein.
      suche(filter ? '' : eingabe.value.trim());
    });

    eingabe.addEventListener('keydown', (e) => {
      if (liste.hidden) {
        if (e.key === 'ArrowDown') { e.preventDefault(); suche(eingabe.value.trim()); }
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!treffer.length) return;
        aktiv += e.key === 'ArrowDown' ? 1 : -1;
        if (aktiv < 0) aktiv = treffer.length - 1;
        if (aktiv >= treffer.length) aktiv = 0;
        zeichneListe();
        const el = $('.pfeld-treffer.aktiv', liste);
        if (el) el.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter' && treffer.length) {
        // Nichts angesteuert? Dann ist der oberste Vorschlag gemeint.
        e.preventDefault(); waehle(Math.max(aktiv, 0));
      } else if (e.key === 'Escape') {
        e.stopPropagation();      // nur die Liste zu, nicht das Fenster dahinter
        zu();
      }
    });

    liste.addEventListener('mousedown', (e) => {
      const zeile = e.target.closest('[data-i]');
      if (zeile) waehle(Number(zeile.dataset.i));
    });

    eingabe.addEventListener('blur', () => setTimeout(() => {
      if (document.activeElement !== eingabe) zu();
    }, 120));
  });
}

/* Was steht wirklich im Feld? Wurde ein Vorschlag gewaehlt, ist es die ID -
   sonst das, was getippt wurde. Das Backend nimmt beides an. */
function personWert(feld) {
  if (!feld) return '';
  return feld.dataset.id || feld.value.trim();
}

const TABS = {
  uebersicht:    { titel: 'Übersicht',            hinweis: 'Zustand des Bots und die wichtigsten Zahlen.' },
  betrieb:       { titel: 'Live-Betrieb',         hinweis: 'Was gerade läuft, was wartet und was sich aufräumen lässt.' },
  spieler:       { titel: 'Spieler',              hinweis: 'Karten, Infinitydust und Units geben oder nehmen.' },
  karten:        { titel: 'Karten',               hinweis: 'Der komplette Kartenkatalog des Spiels.' },
  statistik:     { titel: 'Statistiken',          hinweis: 'Auswertungen über Kämpfe, Befehle und Einladungen.' },
  rollen:        { titel: 'Rollen & Mitglieder',  hinweis: 'Discord-Rollen vergeben und Mitglieder verwalten.', braucht: 'guild' },
  analyse:       { titel: 'Server-Analyse',       hinweis: 'Chat-Verlauf auswerten und Mitglieder einordnen.',  braucht: 'guild' },
  steuerung:     { titel: 'Bot-Steuerung',        hinweis: 'Alle Schalter des Bots an einer Stelle.', braucht: 'guild' },
  protokolle:    { titel: 'Protokolle',           hinweis: 'Meldungen des Bots und alles, was über die Website gemacht wurde.' },
  einstellungen: { titel: 'Einstellungen',        hinweis: 'Zugang, KI, Ausführung und Darstellung.' },
};

/* ------------------------------------------------------------- Anmeldung -- */
function zeigeAnmeldung() {
  $('#app').hidden = true;
  $('#gate').hidden = false;
  schliesseMenue();
}

async function pruefeAnmeldung() {
  const status = await api('/api/auth/status');
  STATE.auth = status;
  $('#gateTier').textContent = `Zugriff aus: ${status.tier_label}` +
    (status.may_critical ? '' : ' — mächtige Aktionen (Rollen, Kick, Bann) sind hier gesperrt.');

  if (!status.password_configured) {
    $('#gateError').hidden = false;
    $('#gateError').textContent =
      'Es ist kein Passwort gesetzt. Trage WEB_PASSWORD in die .env ein und starte den Dienst neu.';
    $('#gateStepPassword').hidden = true;
    zeigeAnmeldung();
    return false;
  }
  if (status.authenticated) return true;
  if (status.stage === 'pw' && status.discord_configured) {
    $('#gateStepPassword').hidden = true;
    $('#gateStepDiscord').hidden = false;
  }
  zeigeAnmeldung();
  return false;
}

function bindeAnmeldung() {
  $('#gateForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const knopf = $('#gateSubmit');
    knopf.disabled = true;
    knopf.textContent = 'Prüfe …';
    $('#gateError').hidden = true;
    try {
      const antwort = await api('/api/auth/password', { json: { password: $('#gatePassword').value } });
      $('#gatePassword').value = '';
      if (antwort.discord_required) {
        $('#gateStepPassword').hidden = true;
        $('#gateStepDiscord').hidden = false;
        $('#gateSub').textContent = 'Passwort stimmt. Noch ein Schritt.';
      } else {
        await starte();
      }
    } catch (e2) {
      $('#gateError').hidden = false;
      $('#gateError').textContent = e2.message;
    } finally {
      knopf.disabled = false;
      knopf.textContent = 'Anmelden';
    }
  });

  $('#gateDiscord').addEventListener('click', async () => {
    try {
      const { url } = await api('/api/auth/discord/start');
      window.location.href = url;
    } catch (e) {
      $('#gateError').hidden = false;
      $('#gateError').textContent = e.message;
    }
  });

  $('#logout').addEventListener('click', async () => {
    await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
    window.location.reload();
  });
}

/* ---------------------------------------------------------------- Router -- */
function gehZu(tab, options = {}) {
  if (!TABS[tab]) tab = 'uebersicht';
  STATE.tab = tab;
  location.hash = `#/${tab}`;
  $$('.nav-item').forEach((b) => {
    b.classList.toggle('active', b.dataset.tab === tab);
    if (b.dataset.tab === tab) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });
  $$('.tab').forEach((s) => s.classList.toggle('active', s.dataset.tab === tab));
  $('#pageTitle').textContent = TABS[tab].titel;
  $('#pageHint').textContent = TABS[tab].hinweis;
  document.title = `${TABS[tab].titel} · Kartenbot`;
  $('#guildWrap').hidden = !TABS[tab].braucht;
  schliesseMenue();
  $('#content').focus({ preventScroll: true });
  window.scrollTo(0, 0);      // jeder Bereich beginnt oben
  return zeichne(tab, options);
}

function schliesseMenue() {
  $('#sidebar').classList.remove('open');
  sperreRollen();
}

/* Je Bereich läuft immer nur ein Zeichnen auf einmal. Wer schnell hinter-
   einander klickt, bekommt am Ende das Ergebnis des letzten Klicks - und
   nicht das der langsamsten Antwort. */
const _laeufe = {};
function zeichne(tab, options = {}) {
  const lauf = _laeufe[tab] || (_laeufe[tab] = { nummer: 0, kette: Promise.resolve() });
  const meine = ++lauf.nummer;
  lauf.kette = lauf.kette.then(() => (meine === lauf.nummer ? _zeichne(tab, options) : null));
  return lauf.kette;
}

async function _zeichne(tab, options) {
  const ziel = $(`.tab[data-tab="${tab}"]`);
  const offene = options.leise ? $$('details[open][data-merke]', ziel).map((d) => d.dataset.merke) : [];
  const hoehen = options.leise ? $$('.rollbar[id]', ziel).map((el) => [el.id, el.scrollTop]) : [];
  if (!options.leise) {
    ziel.innerHTML = `<div class="panel"><div class="skeleton" style="width:35%"></div>
      <div class="skeleton"></div><div class="skeleton" style="width:70%"></div></div>`;
  }
  $('#refresh').classList.add('laedt');
  try {
    await RENDER[tab](ziel, options);
    // Zentral nach jedem Zeichnen: jedes Personenfeld bekommt seine
    // Vorschlagsliste, und fehlende Namen werden nachgeholt. So muss kein
    // Bereich mehr selbst daran denken — auch kuenftige nicht.
    bindeNamensvorschlaege(ziel);
    const offen = $$('[data-person]', ziel).map((el) => el.dataset.person);
    if (offen.length) ladeNamenNach(offen);
    // Beim stillen Auffrischen bleibt aufgeklappt, was aufgeklappt war.
    $$('details[data-merke]', ziel).forEach((d) => {
      if (offene.includes(d.dataset.merke)) d.open = true;
    });
    hoehen.forEach(([id, wert]) => { const el = document.getElementById(id); if (el) el.scrollTop = wert; });
  } catch (e) {
    // Ein stilles Auffrischen, das scheitert, soll nichts wegwischen.
    if (options.leise) return;
    ziel.innerHTML = `<div class="notice bad"><strong>Das hat nicht geklappt.</strong><br>${esc(e.message)}
      <div style="margin-top:12px"><button class="btn sm" data-nochmal>Noch einmal versuchen</button></div></div>`;
    $('[data-nochmal]', ziel).addEventListener('click', () => zeichne(tab));
  } finally {
    $('#refresh').classList.remove('laedt');
  }
}

/* Diese Bereiche zeigen, was gerade passiert, und frischen sich selbst auf.
   Aber nur, wenn dabei niemand gestört wird. */
const SELBST_FRISCH = ['uebersicht', 'betrieb', 'protokolle'];
function frischeAuf() {
  if (!SELBST_FRISCH.includes(STATE.tab) || document.hidden || $('#app').hidden) return;
  if (!$('#modal').hidden || !$('#palette').hidden) return;
  const ziel = $(`.tab[data-tab="${STATE.tab}"]`);
  if (ziel.contains(document.activeElement) && document.activeElement.matches('input, select, textarea')) return;
  if (String(window.getSelection())) return;          // gerade wird Text markiert
  zeichne(STATE.tab, { leise: true });
}

/* Von überall her: alles zu einer Person zeigen. */
async function oeffneSpieler(id) {
  if (STATE.tab !== 'spieler') await gehZu('spieler');
  const feld = $('#spSuche');
  if (!feld) return;
  feld.value = STATE.namen[id] || id;
  feld.dataset.id = id;
  $('#spGo').click();
  window.scrollTo({ top: 0 });
}

/* ================================ Bereiche ================================ */
const RENDER = {};

/* --------------------------------------------------------------- Übersicht */
RENDER.uebersicht = async (ziel) => {
  const d = await api('/api/overview');
  const z = d.zahlen;
  const logFehler = d.log.fehler_24h || 0;

  ziel.innerHTML = `
    <div class="grid cols-4">
      ${stat(d.online ? 'Bot läuft' : 'Bot offline', d.online ? 'online' : 'offline',
             d.laufzeit_sekunden ? `seit ${dauer(d.laufzeit_sekunden)}` : 'kein Lebenszeichen',
             d.online ? 'good' : 'bad')}
      ${stat('Fehler (24 Std.)', num(logFehler), `${num(d.log.warnungen_24h || 0)} Warnungen`,
             logFehler > 0 ? 'bad' : 'good')}
      ${stat('Spieler', num(z.spieler), `${num(z.karten_gesamt)} Karten insgesamt`)}
      ${stat('Infinitydust', num(z.dust_gesamt), `${num(z.units_gesamt)} Units`)}
    </div>

    <div class="grid cols-2">
      <div class="panel">
        <div class="panel-head"><h2>Zuletzt passiert</h2>
          <p class="muted">Die letzten Ereignisse aus dem Spiel.</p></div>
        ${d.letzte_aktionen.length ? d.letzte_aktionen.slice(0, 12).map((e) => `
          ${zeile(`${e.actor_user_id && e.actor_user_id !== '0' ? `${person(e.actor_user_id)} · ` : ''}
            ${esc(ereignisText(e.event_type))}${
            e.command_name ? ` <span class="mono">/${esc(e.command_name)}</span>` : ''}`,
            `<span class="muted">${vorWieLange(e.created_at)}</span>`)}`).join('') : leer('Noch keine Ereignisse aufgezeichnet.')}
      </div>

      <div class="panel">
        <div class="panel-head"><h2>Technik</h2></div>
        <div class="bar-row"><span class="name">Datenbankgröße</span><span class="val">${bytes(d.db_groesse)}</span></div>
        <div class="bar-row"><span class="name">Laufende Kämpfe und Missionen</span><span class="val">${num(z.sitzungen)}</span></div>
        <div class="bar-row"><span class="name">Server mit Einstellungen</span><span class="val">${num(z.server)}</span></div>
        <div class="bar-row"><span class="name">Letztes Lebenszeichen</span><span class="val">${zeitpunkt(d.letzter_lebenszeichen)}</span></div>
        ${d.log.letzte_fehler.length ? `
          <h3 style="margin-top:18px">Letzte Fehlermeldungen</h3>
          ${d.log.letzte_fehler.map((f) => `
            <details class="info-row" style="margin-top:8px" data-merke="f${f.epoch}">
              <summary><span class="tag bad">Fehler</span>
                <span style="flex:1 1 160px;min-width:0;overflow-wrap:anywhere">${esc(f.text)}</span>
                <span class="muted rechts">${vorWieLange(f.epoch)}</span></summary>
              <div class="why">${zeitpunkt(f.epoch)}
                ${f.verlauf ? `<div class="verlauf">${esc(f.verlauf)}</div>` : ''}</div>
            </details>`).join('')}
          <button class="btn sm" id="zuProtokoll" style="margin-top:6px">Alle Meldungen ansehen</button>` : ''}
      </div>
    </div>`;

  const mehr = $('#zuProtokoll', ziel);
  if (mehr) mehr.addEventListener('click', () => {
    STATE.protokoll = { ...STATE.protokoll, art: 'bot', stufe: 'fehler', suche: '' };
    gehZu('protokolle');
  });
};

/* Eine Zeile: links der Inhalt, rechts Zeit und Knöpfe. */
function zeile(text, rechts = '') {
  return `<div class="zeile"><div class="zeile-text">${text}</div>
    ${rechts ? `<div class="zeile-rechts">${rechts}</div>` : ''}</div>`;
}

/* Mehrere Knöpfe nebeneinander, von denen genau einer gilt. */
function umschalter(name, wahl, eintraege) {
  return `<div class="umschalter" role="group">${eintraege.map(([wert, text, zahl]) =>
    `<button class="btn sm ${wert === wahl ? 'primary' : 'ghost'}" data-${name}="${esc(wert)}"
      aria-pressed="${wert === wahl}">${esc(text)}${
      zahl === undefined ? '' : ` <span class="zahl">${num(zahl)}</span>`}</button>`).join('')}</div>`;
}

function stat(label, wert, sub = '', art = '') {
  return `<div class="stat ${art}"><div class="label">${esc(label)}</div>
    <div class="value">${esc(wert)}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ''}</div>`;
}

function leer(text, icon = '📭') {
  return `<div class="empty"><span class="big" aria-hidden="true">${icon}</span>${esc(text)}</div>`;
}

/* ----------------------------------------------------------------- Spieler */
RENDER.spieler = async (ziel) => {
  const [d, karten] = await Promise.all([api('/api/players'), ladeKarten()]);
  merkeNamen(d.namen);
  // Auch die einzelnen Styles (Iron-Man) vorschlagen, sonst weiß niemand, wie sie heißen.
  setzeQuelle('karte', karten.flatMap((k) => [
    { name: k.name, unter: k.seltenheit || '' },
    ...(k.varianten || []).map((v) => ({ name: v.name, unter: v.nur_admin ? 'nur über Admins' : v.anzeige || 'Style' })),
  ]));

  ziel.innerHTML = `
    <div class="panel">
      <div class="panel-head"><h2>Spieler nachschlagen</h2>
        <p class="muted">Name oder Discord-ID eingeben — du bekommst alles zu dieser Person.</p></div>
      <div class="form-row">
        <label class="field"><span>Name oder Discord-ID</span>
          ${personenFeld('spSuche', 'z. B. Basti')}</label>
        <div class="neben-feld"><button class="btn primary" id="spGo">Anzeigen</button></div>
      </div>
      <div id="spDetail"></div>
    </div>

    <div class="panel" id="aktPanel">
      <div class="panel-head"><h2>Geben und nehmen</h2>
        <p class="muted">Wirkt sofort in der Datenbank des Bots — genau wie die Befehle im Discord.</p></div>
      <div class="form-row">
        <label class="field"><span>An wen</span>
          ${personenFeld('aktUser')}
          <span class="hint">Auswählen fügt zur Liste hinzu — es gehen auch mehrere.</span></label>
        <label class="field"><span>Was</span>
          <select id="aktWas">
            <option value="infinitydust">Infinitydust</option>
            <option value="units">Units</option>
            <option value="karte">Karte</option>
            <option value="gruppe">Alle Karten einer Seltenheit</option>
          </select></label>
        <label class="field" id="aktKarteWrap" hidden><span>Karte</span>
          ${auswahlFeld('aktKarte', 'Name eingeben', 'karte')}</label>
        <label class="field" id="aktGruppeWrap" hidden><span>Seltenheit</span>
          <select id="aktGruppe"></select></label>
        <label class="field" id="aktMengeWrap"><span>Menge</span>
          <input id="aktMenge" type="number" min="1" value="1"></label>
      </div>
      <div id="aktEmpfaenger" class="chips" hidden></div>
      <details class="info-row" style="margin-top:14px">
        <summary>Viele auf einmal — Liste einfügen</summary>
        <div class="why">
          <textarea id="aktListe" rows="4" placeholder="Eine ID oder ein Name je Zeile"></textarea>
          <div class="form-actions" style="margin-top:8px">
            <button class="btn sm" id="aktListeUebernehmen">Zur Liste hinzufügen</button>
          </div>
        </div>
      </details>
      <div class="form-actions">
        <button class="btn primary" id="aktGeben">Geben</button>
        <button class="btn danger" id="aktNehmen">Wegnehmen</button>
      </div>
    </div>

    <div class="grid cols-3">
      ${bestenliste('Meiste Karten', d.top_karten)}
      ${bestenliste('Meiste Infinitydust', d.top_dust)}
      ${bestenliste('Meiste Units', d.top_units)}
    </div>`;

  // Seltenheiten füllen
  const seltenheiten = [...new Set(karten.map((k) => k.seltenheit).filter(Boolean))];
  $('#aktGruppe', ziel).innerHTML = seltenheiten.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');

  const wasFeld = $('#aktWas', ziel);
  const passeAn = () => {
    const wert = wasFeld.value;
    $('#aktKarteWrap', ziel).hidden = wert !== 'karte';
    $('#aktGruppeWrap', ziel).hidden = wert !== 'gruppe';
    $('#aktMengeWrap', ziel).hidden = wert === 'gruppe';
  };
  wasFeld.addEventListener('change', passeAn);
  passeAn();

  const zeigeSpieler = async (gesucht) => {
    const id = gesucht || personWert($('#spSuche', ziel));
    if (!id) return;
    const box = $('#spDetail', ziel);
    box.innerHTML = '<div class="skeleton" style="margin-top:20px"></div><div class="skeleton" style="width:60%"></div>';
    try {
      const p = await api(`/api/player/${encodeURIComponent(id)}`);
      box.innerHTML = spielerKarte(p);
      STATE.offenerSpieler = p.user_id;
      ladeNamenNach($$('[data-person]', box).map((el) => el.dataset.person));
      $('#spGeben', box).addEventListener('click', () => {
        ergaenze(p.user_id);
        $('#aktPanel', ziel).scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      $('#spZu', box).addEventListener('click', () => {
        STATE.offenerSpieler = null;
        box.innerHTML = '';
        $('#spSuche', ziel).value = '';
        delete $('#spSuche', ziel).dataset.id;
      });
    } catch (e) {
      STATE.offenerSpieler = null;
      box.innerHTML = `<div class="notice bad" style="margin-top:20px">${esc(e.message)}</div>`;
    }
  };
  $('#spGo', ziel).addEventListener('click', () => zeigeSpieler());
  $('#spSuche', ziel).addEventListener('keydown', (e) => {
    // Nur absenden, wenn gerade KEIN Vorschlag ausgewaehlt wird - sonst
    // wuerde Enter beides zugleich tun.
    const liste = e.target.closest('[data-pfeld]')?.querySelector('.pfeld-liste');
    if (e.key === 'Enter' && (!liste || liste.hidden)) zeigeSpieler();
  });

  /* Empfängerliste. Eine Aktion soll nicht nur eine Person treffen können —
     wer zehn Leuten dasselbe geben will, soll es nicht zehnmal tippen. */
  const empfaenger = [];
  const zeichneEmpfaenger = () => {
    const box = $('#aktEmpfaenger', ziel);
    box.hidden = !empfaenger.length;
    box.innerHTML = empfaenger.map((e, i) => `
      <span class="chip">${esc(e.name || e.id)}
        <button type="button" class="chip-weg" data-i="${i}"
                aria-label="${esc(e.name || e.id)} entfernen">×</button></span>`).join('')
      + (empfaenger.length > 1
        ? `<button class="btn sm ghost" id="aktLeeren">alle ${empfaenger.length} entfernen</button>` : '');
    $$('.chip-weg', box).forEach((b) => b.addEventListener('click', () => {
      empfaenger.splice(Number(b.dataset.i), 1);
      zeichneEmpfaenger();
    }));
    const leeren = $('#aktLeeren', box);
    if (leeren) leeren.addEventListener('click', () => { empfaenger.length = 0; zeichneEmpfaenger(); });
  };

  const ergaenze = (id, name) => {
    if (!id || empfaenger.some((e) => e.id === id)) return;   // keine Doppelten
    empfaenger.push({ id, name: name || STATE.namen[id] || id });
    zeichneEmpfaenger();
  };

  // Wer im Feld etwas auswählt, landet in der Liste - das Feld wird wieder leer.
  const userFeld = $('#aktUser', ziel);
  userFeld.addEventListener('change', () => {
    const wert = personWert(userFeld);
    if (!wert) return;
    ergaenze(wert, userFeld.dataset.id ? userFeld.value : null);
    userFeld.value = '';
    delete userFeld.dataset.id;
  });

  $('#aktListeUebernehmen', ziel).addEventListener('click', async () => {
    const zeilen = $('#aktListe', ziel).value.split('\n').map((z) => z.trim()).filter(Boolean);
    if (!zeilen.length) return;
    let unbekannt = 0;
    for (const zeile of zeilen) {
      if (/^\d+$/.test(zeile)) { ergaenze(zeile); continue; }
      // Namen muessen erst zu einer ID werden - eindeutig oder gar nicht.
      try {
        const d = await api(`/api/names/search?q=${encodeURIComponent(zeile)}`);
        const genau = d.treffer.filter((t) => t.name.toLowerCase() === zeile.toLowerCase());
        const treffer = genau.length === 1 ? genau[0] : (d.treffer.length === 1 ? d.treffer[0] : null);
        if (treffer) ergaenze(treffer.id, treffer.name); else unbekannt++;
      } catch { unbekannt++; }
    }
    $('#aktListe', ziel).value = '';
    if (unbekannt) {
      toast(`${unbekannt === 1 ? 'Eine Zeile war nicht eindeutig und wurde'
        : `${unbekannt} Zeilen waren nicht eindeutig und wurden`} nicht übernommen. `
        + 'Dort hilft die Discord-ID.', 'bad');
    }
  });

  const fuehreAus = async (entfernen) => {
    // Was noch im Feld steht, aber nicht bestätigt wurde, zählt trotzdem —
    // sonst wäre es überraschend, wenn nichts passiert.
    const offen = personWert(userFeld);
    if (offen) { ergaenze(offen); userFeld.value = ''; delete userFeld.dataset.id; }

    const ziele = empfaenger.map((e) => e.id);
    const was = wasFeld.value;
    const menge = parseInt($('#aktMenge', ziel).value, 10) || 1;
    if (!ziele.length) return toast('Bitte zuerst mindestens eine Person auswählen.', 'bad');
    const user = ziele[0];

    let pfad, koerper, beschreibung;
    if (was === 'karte') {
      const karte = $('#aktKarte', ziel).value.trim();
      if (!karte) return toast('Bitte eine Karte auswählen.', 'bad');
      pfad = '/api/actions/card';
      koerper = { user_id: user, card_name: karte, amount: menge, remove: entfernen };
      beschreibung = `${menge}× „${karte}“`;
    } else if (was === 'gruppe') {
      const seltenheit = $('#aktGruppe', ziel).value;
      pfad = '/api/actions/rarity-group';
      koerper = { user_id: user, rarity: seltenheit, remove: entfernen };
      beschreibung = `alle Karten der Seltenheit „${seltenheit}“`;
    } else {
      pfad = '/api/actions/currency';
      koerper = { currency: was, user_id: user, amount: menge, remove: entfernen };
      beschreibung = `${num(menge)} ${was === 'units' ? 'Units' : 'Infinitydust'}`;
    }

    const ok = await bestaetige({
      titel: entfernen ? 'Wirklich wegnehmen?' : 'Wirklich geben?',
      vorschau: `<p>Das passiert gleich:</p>
        <div class="notice" style="margin-top:12px">
          <strong>${esc(beschreibung)}</strong><br>
          ${entfernen ? 'wird abgezogen von' : 'geht an'}
          ${ziele.length === 1
            ? empfaenger[0].name ? `<strong>${esc(empfaenger[0].name)}</strong>` : `<span class="mono">${esc(user)}</span>`
            : `<strong>${ziele.length} Personen</strong>`}
        </div>
        ${ziele.length > 1 ? `<div class="chips" style="margin-top:10px">${
          empfaenger.map((e) => `<span class="chip">${esc(e.name || e.id)}</span>`).join('')}</div>` : ''}`,
      gefahr: entfernen,
      knopfText: entfernen ? 'Ja, wegnehmen' : 'Ja, geben',
    });
    if (!ok) return;

    try {
      // Der Reihe nach, nicht alle gleichzeitig: die Datenbank des Bots hat
      // nur eine Schreibverbindung, und bei einem Fehler ist so klar, wo.
      const gelungen = [];
      const misslungen = [];
      const zurueck = [];      // je Person: was "Rückgängig" zurückbucht
      let antwort = null;
      for (const id of ziele) {
        try {
          antwort = await api(pfad, { json: { ...koerper, user_id: id } });
          gelungen.push(id);
          const buchungen = gegenbuchungen(pfad, koerper, antwort);
          if (buchungen.length) zurueck.push(buchungen);
        } catch (e) {
          misslungen.push({ id, grund: e.message });
        }
      }

      if (!gelungen.length) {
        return fehler(new Error(misslungen[0] ? misslungen[0].grund : 'Nichts ausgeführt.'));
      }

      const text = ziele.length === 1
        ? erfolgstext(was, antwort, entfernen)
        : `${beschreibung} ${entfernen ? 'abgezogen von' : 'gegeben an'} `
          + `${gelungen.length} von ${ziele.length} Personen.`;
      // Wurde nichts gebucht, gibt es auch nichts zurückzunehmen.
      toast(text, misslungen.length ? 'bad' : 'ok', zurueck.length ? {
        label: 'Rückgängig',
        run: async () => {
          await nimmZurueck(zurueck);
          if (STATE.tab === 'spieler') zeichne('spieler', { leise: true });
        },
      } : null);
      if (misslungen.length) {
        toast(`${misslungen.length} fehlgeschlagen: ${misslungen[0].grund}`, 'bad');
      }
      empfaenger.length = 0;
      zeichneEmpfaenger();
      // Zeigen, bei wem es angekommen ist - auch in den Ranglisten darunter.
      if (ziele.length === 1) STATE.offenerSpieler = ziele[0];
      zeichne('spieler', { leise: true });
    } catch (e) { fehler(e); }
  };
  $('#aktGeben', ziel).addEventListener('click', (e) => gesperrt(e.currentTarget, () => fuehreAus(false)));
  $('#aktNehmen', ziel).addEventListener('click', (e) => gesperrt(e.currentTarget, () => fuehreAus(true)));

  // Wer neu lädt oder zurückkommt, sieht die Person wieder, bei der er war.
  if (STATE.offenerSpieler) {
    $('#spSuche', ziel).value = STATE.namen[STATE.offenerSpieler] || STATE.offenerSpieler;
    $('#spSuche', ziel).dataset.id = STATE.offenerSpieler;
    zeigeSpieler(STATE.offenerSpieler);
  }
};

/* Was "Rückgängig" für eine Person zurückbuchen muss: genau das, was laut
   Antwort wirklich gebucht wurde. Beim Wegnehmen ist das oft weniger als
   verlangt, bei einer Seltenheit zählt jede Karte für sich. */
function gegenbuchungen(pfad, koerper, antwort) {
  const remove = !koerper.remove;
  if (antwort.einzeln) {
    return antwort.einzeln.filter((e) => e.gebucht > 0).map((e) => ({
      pfad: '/api/actions/card',
      json: { user_id: e.user_id, card_name: e.karte, amount: e.gebucht, remove },
    }));
  }
  if (!(antwort.gebucht > 0)) return [];
  return [{ pfad, json: { ...koerper, user_id: antwort.user_id, amount: antwort.gebucht, remove } }];
}

/* Bucht zurück, eine Liste von Gegenbuchungen je Person. Was nicht klappt,
   wird gemeldet - der Rest läuft trotzdem weiter. */
async function nimmZurueck(personen) {
  let ganz = 0;
  let grund = '';
  for (const buchungen of personen) {
    let vollstaendig = true;
    for (const b of buchungen) {
      try {
        const antwort = await api(b.pfad, { json: b.json });
        if (antwort.gebucht < b.json.amount) {
          vollstaendig = false;
          grund = grund || antwort.hinweis || 'Es war weniger vorhanden.';
        }
      } catch (e) {
        vollstaendig = false;
        grund = grund || e.message;
      }
    }
    if (vollstaendig) ganz++;
  }
  if (ganz === personen.length) toast(`Zurückgenommen (${ganz}).`, 'ok');
  else toast(`Nur bei ${ganz} von ${personen.length} vollständig zurückgenommen: ${grund}`, 'bad');
}

function erfolgstext(was, antwort, entfernen) {
  if (was === 'gruppe') {
    const n = antwort.einzeln.filter((e) => e.gebucht > 0).length;
    return `${n} ${n === 1 ? 'Karte' : 'Karten'} ${entfernen ? 'entfernt' : 'vergeben'}.`;
  }
  if (was === 'karte') return `${antwort.gebucht}× „${antwort.karte}“ ${entfernen ? 'entfernt' : 'vergeben'}.`;
  return `${num(antwort.gebucht)} ${antwort.waehrung} ${entfernen ? 'abgezogen' : 'gutgeschrieben'}` +
    ` (neuer Stand: ${num(antwort.nachher)}).`;
}

function bestenliste(titel, zeilen, leerText = 'Noch keine Daten.') {
  const max = Math.max(1, ...zeilen.map((z) => Number(z.wert) || 0));
  return `<div class="panel"><div class="panel-head"><h3>${esc(titel)}</h3></div>
    ${zeilen.length ? zeilen.slice(0, 12).map((z) => `
      <div class="bar-row">
        <span class="name">${person(z.user_id)}</span>
        <span class="val">${num(z.wert)}</span>
        <span class="track"><span class="fill" style="width:${(Number(z.wert) || 0) / max * 100}%"></span></span>
      </div>`).join('') : leer(leerText)}
  </div>`;
}

/* Ein aufklappbarer Abschnitt mit Anzahl. Leere Abschnitte fallen weg: Was es
   zu einer Person nicht gibt, braucht auch keine Überschrift. */
function abschnitt(titel, zeilen, zeichneZeile, { offen = false, anzahl = zeilen.length } = {}) {
  if (!zeilen.length) return '';
  return `<details class="info-row" ${offen ? 'open' : ''} data-merke="${esc(titel)}">
    <summary><strong>${esc(titel)}</strong><span class="muted rechts">${num(anzahl)}</span></summary>
    <div class="why"><div class="rollbar">${zeilen.map(zeichneZeile).join('')}</div></div>
  </details>`;
}

function spielerKarte(p) {
  const tags = (p.profile || []).flatMap((x) => x.tags || []);
  const urteile = (p.profile || []).filter((x) => x.ai_summary);
  const kaempfe = p.siege + p.niederlagen;
  const wann = (z) => `<span class="muted">${vorWieLange(z)}</span>`;
  const zeit = (z) => `<span class="muted">${zeitpunkt(z)}</span>`;

  return `
    <div class="panel-head" style="margin:22px 0 14px">
      <h2 style="overflow-wrap:anywhere">${person(p.user_id, { fest: true })}</h2>
      <div class="spacer"></div>
      <button class="btn sm" id="spGeben">Geben oder nehmen</button>
      <button class="btn sm ghost" id="spZu">Schließen</button>
    </div>
    <div class="grid cols-4">
      ${stat('Karten', num(p.karten_gesamt), `${num(p.karten_verschieden)} verschiedene`)}
      ${stat('Infinitydust', num(p.infinitydust))}
      ${stat('Units', num(p.units))}
      ${stat('Siegquote', kaempfe ? `${num(p.siegquote)} %` : '—',
             kaempfe ? `${num(p.siege)} Siege, ${num(p.niederlagen)} Niederlagen` : 'noch kein Kampf')}
    </div>
    <p class="muted" style="margin:14px 0">
      ${p.ereignisse_gesamt ? `${anzahl(p.ereignisse_gesamt, 'Ereignis', 'Ereignisse')} aufgezeichnet
        · zuerst am ${zeitpunkt(p.zuerst_gesehen)} · zuletzt ${vorWieLange(p.zuletzt_gesehen)}`
        : 'Von dieser Person ist noch kein Ereignis aufgezeichnet.'}
      ${p.daily && p.daily.last_daily ? `<br>Tagesbelohnung zuletzt abgeholt ${vorWieLange(p.daily.last_daily)}
        · ${anzahl(p.daily.mission_count || 0, 'Mission', 'Missionen')} im laufenden Zeitraum` : ''}
      ${p.einladungen && p.einladungen.completed_invites
        ? `<br>${num(p.einladungen.completed_invites)} Mitspieler geworben` : ''}
    </p>
    ${tags.length ? `<div class="tags" style="margin-bottom:14px">
      ${tags.map((t) => `<span class="tag accent" title="${esc(t.grund || '')}">${esc(t.label || t)}</span>`).join('')}
    </div>` : ''}
    ${urteile.map((x) => `<div class="notice" style="margin-bottom:14px">
      <strong>Einschätzung der KI</strong><br>${esc(x.ai_summary)}</div>`).join('')}
    ${(p.team || []).length ? `<div class="tags" style="margin-bottom:14px">
      <span class="muted">Team:</span> ${p.team.map((k) => `<span class="tag">${esc(k)}</span>`).join('')}</div>` : ''}

    ${p.karten.length ? '' : `<div class="notice" style="margin-bottom:14px">Diese Person besitzt noch keine Karten.</div>`}
    ${abschnitt('Karten', p.karten, (k) => zeile(esc(k.karten_name), `<span class="mono">${num(k.anzahl)}×</span>`),
                { offen: true })}
    ${abschnitt('Kämpfe', p.kaempfe, (k) => zeile(
      `<span class="tag ${k.gewonnen ? 'ok' : 'bad'}">${k.gewonnen ? 'gewonnen' : 'verloren'}</span>
       mit <strong>${esc(k.held)}</strong> gegen ${esc(k.gegner_held)}
       ${k.gegner_id && k.gegner_id !== '0' ? `(${person(k.gegner_id)})` : ''}
       <span class="muted">${esc([k.art, k.runden ? `${k.runden} Runden` : ''].filter(Boolean).join(' · '))}</span>`,
      wann(k.created_at)), { anzahl: kaempfe })}
    ${p.pro_tag.length || p.top_helden.length || p.top_befehle.length ? `
      <details class="info-row" data-merke="Vorlieben">
        <summary><strong>Aktivität und Vorlieben</strong></summary>
        <div class="why">
          ${p.pro_tag.length ? tagesSaeulen(p.pro_tag) : ''}
          <div class="grid cols-2" style="margin-top:16px">
            ${p.top_helden.length ? `<div><h4>Meistgespielte Helden</h4>${balkenZeilen(p.top_helden, 'name', 'count')}</div>` : ''}
            ${p.top_befehle.length ? `<div><h4>Meistgenutzte Befehle</h4>${balkenZeilen(p.top_befehle, 'name', 'count')}</div>` : ''}
          </div>
        </div>
      </details>` : ''}
    ${abschnitt('Missionen', p.missionen, (m) => zeile(
      `${statusTag(m.status)} ${esc(m.name || `Mission ${m.id}`)}`, wann(m.created_at)))}
    ${abschnitt('Verbesserte Karten', p.buffs || [], (b) => zeile(
      `<strong>${esc(b.card_name)}</strong> ${b.buff_type === 'health' ? 'Lebenspunkte'
        : `Schaden${b.attack_number ? ` von Angriff ${esc(b.attack_number)}` : ''}`} +${num(b.buff_amount)}`))}
    ${abschnitt('Angebote im Handelsposten', p.handel, (h) => zeile(
      `<strong>${esc(h.card_name)}</strong> für ${num(h.preis)} <span class="muted mono">${esc(h.code)}</span>`,
      wann(h.timestamp)))}
    ${abschnitt('Einladungen', p.einladungsverlauf, (e) => zeile(
      `${statusTag(e.status)} ${e.inviter_id === p.user_id ? `hat ${person(e.invitee_id)} eingeladen`
        : `wurde von ${person(e.inviter_id)} eingeladen`}`, wann(e.created_at)))}
    ${abschnitt('Infinitydust von Hand gebucht', p.dust_protokoll || [], (b) => zeile(dustText(b), zeit(b.created_at)))}
    ${abschnitt('Rollen', p.rollen_verlauf || [], (v) => zeile(
      `${v.action === 'add' ? 'bekam' : 'verlor'} ${rollenName(v.role_id)}
       ${v.actor ? `<span class="muted">durch ${esc(v.actor)}</span>` : ''}`, zeit(v.created_at)))}
    ${abschnitt('Moderation', p.moderation || [], (m) => zeile(esc(m.kind), zeit(m.created_at)))}
    ${abschnitt('Letzte Ereignisse', p.ereignisse || [], (e) => zeile(
      `${esc(ereignisText(e.event_type))}
       ${e.command_name ? `<span class="mono">/${esc(e.command_name)}</span>` : ''}
       <span class="muted">${esc([e.hero_name, e.attack_name].filter(Boolean).join(' · '))}</span>
       ${e.actor_user_id && e.actor_user_id !== p.user_id && e.actor_user_id !== '0'
         ? `durch ${person(e.actor_user_id)}` : ''}`, wann(e.created_at)), { anzahl: p.ereignisse_gesamt })}`;
}

/* „hat 500 gegeben" oder „hat 500 abgezogen". Wurde weniger gebucht als
   verlangt, steht beides da - dann reichte das Guthaben nicht. */
function dustText(b, wem = '') {
  const weg = /^(remove|take|sub)/.test(b.action || '');
  const wenn = b.applied_amount !== b.requested_amount
    ? ` <span class="muted">(verlangt waren ${num(b.requested_amount)})</span>` : '';
  return `${b.actor_id && b.actor_id !== '0' ? person(b.actor_id) : 'Die Website'} hat ${wem}
    <strong>${num(b.applied_amount)} Infinitydust</strong> ${weg ? 'abgezogen' : 'gegeben'}${wenn}`;
}

/* ------------------------------------------------------------------ Karten */
let _kartenCache = null;
async function ladeKarten() {
  if (_kartenCache) return _kartenCache;
  const d = await api('/api/cards');
  _kartenCache = d.karten || [];
  return _kartenCache;
}

/* Zwei Ansichten: die Liste wie bisher, und Kacheln zum Stoebern. Ein Klick
   auf eine Kachel oeffnet die Karte gross - dort wird auch bearbeitet. */

const KNOPFFARBEN = { red: 'Rot', blue: 'Blau', green: 'Grün', grey: 'Grau' };

/* In den Karten stehen mehrere Schreibweisen für dieselbe Farbe. Der Bot
   versteht sie alle, die Seite zeigt nur die vier oben. */
const FARB_ALIASE = {
  danger: 'red', rot: 'red',
  primary: 'blue', blurple: 'blue', blau: 'blue',
  success: 'green', 'grün': 'green', gruen: 'green',
  secondary: 'grey', gray: 'grey', grau: 'grey',
};

function knopfFarbe(wert) {
  const w = String(wert || '').trim().toLowerCase();
  return FARB_ALIASE[w] || (KNOPFFARBEN[w] ? w : 'grey');
}

/* Der Umschalter ganz oben: gruen die Helden, rot die Schurken.
   Zwei Welten, dieselbe Engine - beide lassen sich testen. */
function bereichsSchalter() {
  const b = STATE.kartenBereich;
  return `
    <div class="bereich-schalter" role="group" aria-label="Helden oder Schurken">
      <button class="bereich helden ${b === 'helden' ? 'aktiv' : ''}" data-bereich="helden" aria-pressed="${b === 'helden'}">
        <span class="bereich-icon">🦸</span>
        <span><strong>Helden</strong><small>Karten der Spieler</small></span>
      </button>
      <button class="bereich schurken ${b === 'schurken' ? 'aktiv' : ''}" data-bereich="schurken" aria-pressed="${b === 'schurken'}">
        <span class="bereich-icon">🦹</span>
        <span><strong>Schurken</strong><small>Missionen und Bosse</small></span>
      </button>
    </div>`;
}

function bindeBereichsSchalter(ziel) {
  $$('[data-bereich]', ziel).forEach((b) => b.addEventListener('click', () => {
    if (STATE.kartenBereich === b.dataset.bereich) return;
    STATE.kartenBereich = b.dataset.bereich;
    localStorage.setItem('kbweb.kartenBereich', STATE.kartenBereich);
    STATE.offeneKarte = null;
    STATE.offenerSchurke = null;
    zeichne('karten');
  }));
}

RENDER.karten = async (ziel, optionen = {}) => {
  if (STATE.kartenBereich === 'schurken') return zeichneSchurken(ziel, optionen);

  const [karten, geaendert] = await Promise.all([
    ladeKarten(),
    api('/api/karten/aenderungen').then((d) => d.aenderungen).catch(() => ({})),
  ]);
  setzeQuelle('karte', karten.map((k) => ({ name: k.name, unter: k.seltenheit || '' })));
  const seltenheiten = [...new Set(karten.map((k) => k.seltenheit).filter(Boolean))];

  // Eine einzelne Karte gross? Dann nur die zeichnen.
  const offen = optionen.karte || STATE.offeneKarte;
  if (offen) {
    const karte = karten.find((k) => k.name === offen);
    if (karte) return zeichneEinzelkarte(ziel, karte, geaendert[karte.name], seltenheiten);
    STATE.offeneKarte = null;      // Karte gibt es nicht mehr
  }

  const ansicht = STATE.kartenAnsicht;
  ziel.innerHTML = `
    ${bereichsSchalter()}
    <div class="panel">
      <div class="panel-head"><h2>Kartenkatalog</h2>
        <p class="muted">${num(karten.length)} Karten aus dem Spiel. Diese Liste kommt direkt aus
          dem Bot — was hier nicht steht, lässt sich auch nicht vergeben.
          ${Object.keys(geaendert).length
            ? `<br><strong>${Object.keys(geaendert).length}</strong> ${Object.keys(geaendert).length === 1
              ? 'Karte ist' : 'Karten sind'} über diese Seite geändert.`
            : ''}</p>
        <div class="spacer"></div>
        ${umschalter('ansicht', ansicht, [['liste', '☰ Liste'], ['kacheln', '▦ Kacheln']])}
      </div>
      <div class="form-row">
        <label class="field"><span>Suchen</span>${auswahlFeld('kSuche', 'Name oder Beschreibung', 'karte',
          { filter: true, wert: STATE.kartenFilter.suche })}</label>
        <label class="field"><span>Seltenheit</span>
          <select id="kSeltenheit"><option value="">alle</option>
            ${seltenheiten.map((s) => `<option value="${esc(s)}" ${s === STATE.kartenFilter.seltenheit
              ? 'selected' : ''}>${esc(s)}</option>`).join('')}
          </select></label>
      </div>
      <p class="muted" id="kAnzahl" style="margin-top:12px"></p>
      <div id="kListe" style="margin-top:8px"></div>
    </div>`;

  bindeBereichsSchalter(ziel);
  $$('[data-ansicht]', ziel).forEach((b) => b.addEventListener('click', () => {
    STATE.kartenAnsicht = b.dataset.ansicht;
    localStorage.setItem('kbweb.kartenAnsicht', STATE.kartenAnsicht);
    zeichne('karten');
  }));

  const zeichneListe = () => {
    const suche = $('#kSuche', ziel).value.trim().toLowerCase();
    const seltenheit = $('#kSeltenheit', ziel).value;
    STATE.kartenFilter = { suche: $('#kSuche', ziel).value, seltenheit };
    const treffer = karten.filter((k) => {
      if (seltenheit && k.seltenheit !== seltenheit) return false;
      if (!suche) return true;
      return `${k.name} ${k.beschreibung || ''}`.toLowerCase().includes(suche);
    });
    $('#kAnzahl', ziel).textContent = `${num(treffer.length)} von ${num(karten.length)} Karten`;

    if (!treffer.length) {
      $('#kListe', ziel).innerHTML = leer('Keine Karte passt zu dieser Suche.', '🔍');
      return;
    }

    $('#kListe', ziel).innerHTML = ansicht === 'kacheln'
      ? `<div class="kachel-gitter">${treffer.map((k) => `
          <button class="kachel" data-oeffne="${esc(k.name)}">
            ${k.bild ? `<img src="${esc(k.bild)}" alt="" loading="lazy">`
                     : '<div class="kachel-ohne-bild">🃏</div>'}
            <div class="kachel-text">
              <strong>${esc(k.name)}</strong>
              <span class="muted">${esc(k.seltenheit || '?')} · ${num(k.hp)} HP</span>
              ${geaendert[k.name] ? '<span class="tag accent">geändert</span>' : ''}
              ${designKennzeichen(k)}
            </div>
          </button>`).join('')}</div>`
      : treffer.map((k) => `
          <button class="karten-zeile" data-oeffne="${esc(k.name)}">
            <span class="zeile-text"><strong>${esc(k.name)}</strong>
              <span class="muted"> · ${esc(k.seltenheit || '?')} · ${num(k.hp)} HP
              · ${k.angriffe.length} Angriffe</span>
              ${geaendert[k.name] ? '<span class="tag accent">geändert</span>' : ''}
              ${designKennzeichen(k)}</span>
            <span class="muted" aria-hidden="true">›</span>
          </button>`).join('');

    $$('[data-oeffne]', ziel).forEach((el) => el.addEventListener('click', () => {
      STATE.offeneKarte = el.dataset.oeffne;
      zeigeEinzeln();
    }));
  };
  $('#kSuche', ziel).addEventListener('input', zeichneListe);
  $('#kSeltenheit', ziel).addEventListener('change', zeichneListe);
  zeichneListe();
};

/* Eine Karte aufschlagen und wieder zuklappen. Beim Zurückgehen steht die
   Liste dort, wo man sie verlassen hat - nicht wieder ganz oben. */
async function zeigeEinzeln() {
  STATE.kartenHoehe = window.scrollY;
  await zeichne('karten');
  window.scrollTo(0, 0);
}
async function zeigeListe() {
  STATE.offeneKarte = null;
  STATE.offenerSchurke = null;
  await zeichne('karten');
  window.scrollTo(0, STATE.kartenHoehe);
}

/* ---------------------------------------------------------------- Schurken */
/* Die Gegner aus den Missionen. Jede Operation hat 3 kleine Gegner und einen
   Boss - und weil sie ganz normale Karten sind, laesst sich auch fuer sie
   ausrechnen, wie sie gegen die Spielerkarten dastehen. */

let _schurkenCache = null;
async function ladeSchurken() {
  if (_schurkenCache) return _schurkenCache;
  _schurkenCache = await api('/api/missionen');
  return _schurkenCache;
}

const ROLLEN = { boss: 'Boss', klein: 'kleiner Gegner' };

async function zeichneSchurken(ziel, optionen = {}) {
  const d = await ladeSchurken();
  const gegner = d.gegner || [];

  if (!d.verfuegbar || !gegner.length) {
    ziel.innerHTML = `${bereichsSchalter()}
      <div class="panel">${leer('Die Missionsgegner konnten nicht geladen werden. '
        + 'Ist der Bot-Ordner eingebunden?', '🦹')}</div>`;
    return bindeBereichsSchalter(ziel);
  }

  const offen = optionen.schurke || STATE.offenerSchurke;
  if (offen) {
    const einer = gegner.find((g) => g.name === offen);
    if (einer) return zeichneEinzelschurke(ziel, einer);
    STATE.offenerSchurke = null;
  }

  const f = STATE.schurkenFilter;
  ziel.innerHTML = `
    ${bereichsSchalter()}
    <div class="panel">
      <div class="panel-head"><h2>Missionsgegner</h2>
        <p class="muted">${num(gegner.length)} Gegner aus ${d.operationen.length} Operationen.
          Jede hat drei kleine Gegner und einen Boss. Auch sie lassen sich testen —
          dann steht da, wie sie gegen die Karten der Spieler abschneiden.</p>
      </div>
      <div class="form-row">
        <label class="field"><span>Operation</span>
          <select id="sOperation"><option value="">alle</option>
            ${d.operationen.map((o) => `<option value="${esc(o.schluessel)}" ${o.schluessel === f.op ? 'selected' : ''}>${esc(o.name)}
              — Boss: ${esc(o.boss || '?')}</option>`).join('')}
          </select></label>
        <label class="field"><span>Art</span>
          <select id="sRolle"><option value="">alle</option>
            <option value="boss" ${f.rolle === 'boss' ? 'selected' : ''}>nur Bosse</option>
            <option value="klein" ${f.rolle === 'klein' ? 'selected' : ''}>nur kleine Gegner</option>
          </select></label>
        <label class="field"><span>Suchen</span>
          <input id="sSuche" placeholder="Name" value="${esc(f.suche)}"></label>
      </div>
      <p class="muted" id="sAnzahl" style="margin-top:12px"></p>
      <div id="sListe" style="margin-top:8px"></div>
    </div>`;

  bindeBereichsSchalter(ziel);

  const zeichneListe = () => {
    const op = $('#sOperation', ziel).value;
    const rolle = $('#sRolle', ziel).value;
    const suche = $('#sSuche', ziel).value.trim().toLowerCase();
    STATE.schurkenFilter = { op, rolle, suche: $('#sSuche', ziel).value };
    const treffer = gegner.filter((g) => {
      if (op && g.operation !== op) return false;
      if (rolle && g.rolle !== rolle) return false;
      if (suche && !`${g.name} ${g.beschreibung || ''}`.toLowerCase().includes(suche)) return false;
      return true;
    });
    $('#sAnzahl', ziel).textContent = `${num(treffer.length)} von ${num(gegner.length)} Gegnern`;

    $('#sListe', ziel).innerHTML = treffer.length
      ? `<div class="kachel-gitter">${treffer.map((g) => `
          <button class="kachel ${g.rolle === 'boss' ? 'boss' : ''}" data-schurke="${esc(g.name)}">
            ${g.bild ? `<img src="${esc(g.bild)}" alt="" loading="lazy">`
                     : '<div class="kachel-ohne-bild">🦹</div>'}
            <div class="kachel-text">
              <strong>${esc(g.name)}</strong>
              <span class="muted">${esc(g.operation_name)} · ${num(g.hp)} HP</span>
              <span class="tag ${g.rolle === 'boss' ? 'accent' : ''}">${esc(ROLLEN[g.rolle] || g.rolle)}</span>
            </div>
          </button>`).join('')}</div>`
      : leer('Kein Gegner passt zu dieser Auswahl.', '🔍');

    $$('[data-schurke]', ziel).forEach((el) => el.addEventListener('click', () => {
      STATE.offenerSchurke = el.dataset.schurke;
      zeigeEinzeln();
    }));
  };
  $('#sOperation', ziel).addEventListener('change', zeichneListe);
  $('#sRolle', ziel).addEventListener('change', zeichneListe);
  $('#sSuche', ziel).addEventListener('input', zeichneListe);
  zeichneListe();
}

/* Ein Missionsgegner gross. Bewusst ohne Editor: Diese Gegner stehen im Bot
   und lassen sich nicht über die Website ändern - testen aber schon. */
async function zeichneEinzelschurke(ziel, g) {
  const laeufe = await api(`/api/karten/${encodeURIComponent(g.name)}/testlaeufe`)
    .then((d) => d.laeufe || []).catch(() => []);

  ziel.innerHTML = `
    ${bereichsSchalter()}
    <div class="panel karte-gross">
      <div class="karte-kopf">
        <button class="btn ghost sm" id="sZurueck" aria-label="Zurück zur Übersicht">← Zurück</button>
        <div class="spacer"></div>
        <span class="tag ${g.rolle === 'boss' ? 'accent' : ''}">${esc(ROLLEN[g.rolle] || g.rolle)}</span>
      </div>
      <div class="karte-oben">
        ${g.bild ? `<img class="karte-bild" src="${esc(g.bild)}" alt="">`
                 : '<div class="karte-bild karte-ohne-bild">🦹</div>'}
        <div class="karte-daten">
          <h2>${esc(g.name)}</h2>
          <p class="muted">${esc(g.operation_name)} · ${num(g.hp)} Lebenspunkte
            · ${g.angriffe.length} Angriffe
            ${g.passiv.length ? ` · ${g.passiv.length} passive Wirkungen` : ''}</p>
          ${g.beschreibung ? `<p>${esc(g.beschreibung)}</p>` : ''}
          <p class="hint">Missionsgegner stehen fest im Bot und lassen sich hier
            nicht ändern — testen aber schon.</p>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Testlauf</h3>
        <p class="muted">Wie schlägt sich dieser Gegner gegen die Karten der Spieler?
          ${g.rolle === 'boss' ? 'Ein Boss soll die meisten Kämpfe gewinnen — aber zu besiegen sein.'
                               : 'Ein Gegner der frühen Wellen soll fordern, nicht blockieren.'}</p>
        <div class="spacer"></div>
        <button class="btn primary gross" id="sTestlauf">⚔ Testlauf starten</button>
      </div>
      <div id="tlStatus"></div>
      <div id="tlErgebnis" data-karte="${esc(g.name)}">${testlaufErgebnis(letzterBrauchbarerLauf(laeufe))}</div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Angriffe</h3></div>
      ${g.angriffe.map((a, i) => `
        <details class="info-row" ${i === 0 ? 'open' : ''}>
          <summary><strong>${esc(a.name)}</strong>
            ${a.standard ? '<span class="tag accent">Standard</span>' : ''}
            ${schadenTag(a.schaden)}</summary>
          <div class="why">
            ${a.info ? `<p>${esc(a.info)}</p>` : ''}
            <div class="mono" style="margin-top:8px">
              Schaden ${esc(schadenAlsText(a.schaden) || '—')}
              ${a.abklingzeit ? ` · Abklingzeit ${a.abklingzeit} Runden` : ''}
              ${a.heilung ? ` · heilt ${esc(schadenAlsText(a.heilung))}` : ''}
            </div>
            ${a.wirkungen.length ? `<p class="hint" style="margin-top:8px">
              Nebenwirkungen: ${a.wirkungen.map((w) => esc(w)).join(', ')}</p>` : ''}
          </div>
        </details>`).join('')}
      ${g.passiv.length ? `<p class="hint" style="margin-top:10px">
        Passive Wirkungen: ${g.passiv.map((p) => esc(p)).join(', ')}</p>` : ''}
    </div>`;

  bindeBereichsSchalter(ziel);
  bindeBeurteilen(ziel);
  $('#sZurueck', ziel).addEventListener('click', zeigeListe);
  $('#sTestlauf', ziel).addEventListener('click', () => frageTestlauf(g));

  api('/api/jobs?limit=50').then((d) => {
    const offen = (d.laufend || []).find(
      (j) => j.kind === 'cards.testlauf' && (j.payload || {}).karte === g.name);
    if (offen) beobachteAuftrag(offen.id, $('#tlStatus', ziel), () => ladeTestlauf(g.name));
  }).catch(() => {});
}

/* Eine Karte gross: Bild, alle Werte, Angriffe bearbeiten, Vorschau, Testlauf. */
async function zeichneEinzelkarte(ziel, k, aenderung, seltenheiten) {
  // Die frueheren Testlaeufe gleich mitladen. Faellt es aus, fehlt nur der
  // Ergebnisteil - die Karte selbst muss trotzdem bearbeitbar bleiben.
  const laeufe = await api(`/api/karten/${encodeURIComponent(k.name)}/testlaeufe`)
    .then((d) => d.laeufe || []).catch(() => []);

  ziel.innerHTML = `
    <div class="panel karte-gross">
      <div class="karte-kopf">
        <button class="btn ghost sm" id="kZurueck" aria-label="Zurück zur Übersicht">← Zurück</button>
        <div class="spacer"></div>
        <button class="btn sm" id="kVorschau">Vorschau</button>
      </div>

      <div class="karte-oben">
        ${k.bild ? `<img class="karte-bild" src="${esc(k.bild)}" alt="">`
                 : '<div class="karte-bild karte-ohne-bild">🃏</div>'}
        <div class="karte-daten">
          <h2>${esc(k.name)}</h2>
          <p class="muted">${esc(k.seltenheit || '?')} · ${num(k.hp)} Lebenspunkte
            · ${k.angriffe.length} Angriffe
            ${k.varianten.length ? ` · ${anzahl(k.varianten.length, 'Variante', 'Varianten')}` : ''}
            ${designKennzeichen(k)}</p>
          ${k.beschreibung ? `<p>${esc(k.beschreibung)}</p>` : ''}
          ${aenderung ? `<p class="hint">Geändert am ${zeitpunkt(aenderung.geaendert_am)}${
            aenderung.geaendert_von ? ` von ${esc(aenderung.geaendert_von)}` : ''}.</p>` : ''}
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Testlauf</h3>
        <p class="muted">Die Karte tritt gegen alle anderen an — mehrere hundert Kämpfe
          je Paarung. Danach steht schwarz auf weiß, ob sie zu stark, zu schwach oder
          rund ist.</p>
        <div class="spacer"></div>
        <button class="btn sm" id="kKiKampf">🤖 Kontrollkampf</button>
        <button class="btn primary gross" id="kTestlaufGross">⚔ Testlauf starten</button>
      </div>
      <div id="tlStatus"></div>
      <div id="kkErgebnis"></div>
      <div id="tlErgebnis" data-karte="${esc(k.name)}">${testlaufErgebnis(letzterBrauchbarerLauf(laeufe))}</div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Grunddaten</h3></div>
      <div class="form-row">
        <label class="field"><span>Lebenspunkte</span>
          <input type="number" min="1" max="10000" data-feld="hp" value="${esc(k.hp)}"></label>
        <label class="field"><span>Seltenheit</span>
          <select data-feld="seltenheit">${seltenheiten.map((s) =>
            `<option value="${esc(s)}" ${s === k.seltenheit ? 'selected' : ''}>${esc(s)}</option>`).join('')}
          </select></label>
      </div>
      <label class="field" style="margin-top:10px"><span>Beschreibung</span>
        <textarea rows="2" data-feld="beschreibung">${esc(k.beschreibung || '')}</textarea></label>
      <label class="field" style="margin-top:10px"><span>Bildadresse</span>
        <input data-feld="bild" value="${esc(k.bild || '')}" placeholder="https://..."></label>
      <div class="form-row" style="margin-top:10px">
        ${[[2, 'Design 2 (alternatives Bild)'], [3, 'Design 3']].map(([n, titel]) => `
          <label class="field"><span>${titel}</span>
            <input data-feld="bild_${n}" data-design-vorschau="${n}"
                   value="${esc(k[`bild_${n}`] || '')}" placeholder="https://i.imgur.com/….png">
            <img class="design-mini" data-design-bild="${n}" alt="Vorschau Design ${n}"
                 ${k[`bild_${n}`] ? `src="${esc(k[`bild_${n}`])}"` : 'hidden'}></label>`).join('')}
      </div>
      <p class="hint" style="margin-top:6px">Direktlink von imgur
        (<code>https://i.imgur.com/….png</code>). Google-Drive-Freigaben und
        Discord-Anhänge taugen nicht — Discord zeigt sie nicht dauerhaft an.
        Design 3 geht nur zusammen mit Design 2. Ein Design ist nur ein anderes
        Aussehen; Spieler sehen es erst, wenn es ihnen freigeschaltet wurde
        (im Discord mit <code>/design-geben</code>).</p>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Angriffe</h3>
        <p class="muted">Die Anzahl lässt sich nicht ändern — nur die vorhandenen bearbeiten.
          Genau einer muss der Standardangriff sein: der Knopf oben links im Kampf.</p></div>
      ${k.angriffe.map((a, i) => `
        <details class="info-row" ${i === 0 ? 'open' : ''} data-merke="a${i}" data-angriff="${i}">
          <summary><strong>${esc(a.name)}</strong>
            ${a.standard ? '<span class="tag accent">Standard</span>' : ''}
            ${schadenTag(a.schaden)}</summary>
          <div class="why">
            <div class="form-row">
              <label class="field"><span>Name</span>
                <input data-a="name" value="${esc(a.name)}"></label>
              <label class="field"><span>Schaden</span>
                <input data-a="damage" value="${esc(schadenAlsText(a.schaden))}"
                       placeholder="z. B. 12 oder 11-15"></label>
              <label class="field"><span>Abklingzeit (Runden)</span>
                <input type="number" min="0" data-a="cooldown_turns"
                       value="${esc(a.abklingzeit ?? '')}"></label>
            </div>
            <label class="field" style="margin-top:10px"><span>Beschreibung</span>
              <input data-a="info" value="${esc(a.info || '')}"></label>
            <div class="form-row" style="margin-top:10px">
              <label class="field"><span>Knopffarbe</span>
                <select data-a="button_style">${Object.entries(KNOPFFARBEN).map(([w, t]) =>
                  `<option value="${w}" ${w === knopfFarbe(a.knopf) ? 'selected' : ''}>${t}</option>`).join('')}
                </select></label>
              <label class="field"><span>Standardangriff</span>
                <select data-a="is_standard_attack">
                  <option value="0" ${a.standard ? '' : 'selected'}>nein</option>
                  <option value="1" ${a.standard ? 'selected' : ''}>ja</option>
                </select></label>
            </div>
            ${a.wirkungen && a.wirkungen.length ? `<p class="hint" style="margin-top:10px">
              Nebenwirkungen: ${a.wirkungen.map((w) => esc(w)).join(', ')} —
              die bleiben unverändert erhalten.</p>` : ''}
          </div>
        </details>`).join('')}
      <div class="form-actions" style="margin-top:14px">
        <button class="btn primary" id="kSpeichern">Alles speichern</button>
        ${aenderung ? '<button class="btn ghost" id="kZuruecksetzen">Wieder wie im Bot</button>' : ''}
      </div>
    </div>`;

  $('#kZurueck', ziel).addEventListener('click', zeigeListe);

  $('#kVorschau', ziel).addEventListener('click', () => zeigeVorschau(k));

  // Kleine Vorschau neben den Design-Feldern: zeigt sofort, ob der Link ein
  // Bild ist. Laedt es nicht, blendet bindeGlobales() sie wieder aus.
  $$('[data-design-vorschau]', ziel).forEach((feld) => {
    const bild = $(`[data-design-bild="${feld.dataset.designVorschau}"]`, ziel);
    feld.addEventListener('input', () => {
      const wert = feld.value.trim();
      bild.hidden = !/^https?:\/\//i.test(wert);
      if (!bild.hidden) bild.src = wert;
    });
  });
  $('#kTestlaufGross', ziel).addEventListener('click', () => frageTestlauf(k));
  $('#kKiKampf', ziel).addEventListener('click', () => frageKiKampf(k));
  bindeBeurteilen(ziel);

  // Laeuft gerade schon einer fuer diese Karte? Dann direkt weiterverfolgen -
  // sonst stuende der Fortschritt still, nur weil die Seite neu geladen wurde.
  api('/api/jobs?limit=50').then((d) => {
    const offen = (d.laufend || []).find(
      (j) => j.kind === 'cards.testlauf' && (j.payload || {}).karte === k.name);
    if (offen) beobachteAuftrag(offen.id, $('#tlStatus', ziel), () => ladeTestlauf(k.name));
  }).catch(() => {});

  $('#kSpeichern', ziel).addEventListener('click', async () => {
    const aenderungen = {};
    $$('[data-feld]', ziel).forEach((f) => { aenderungen[f.dataset.feld] = f.value; });
    aenderungen.attacks = $$('[data-angriff]', ziel).map((block) => {
      const eintrag = {};
      const knopfVorher = k.angriffe[Number(block.dataset.angriff)].knopf;
      $$('[data-a]', block).forEach((f) => {
        const feld = f.dataset.a;
        if (feld === 'is_standard_attack') eintrag[feld] = f.value === '1';
        else if (feld === 'damage') eintrag[feld] = schadenAusText(f.value);
        // Gleiche Farbe wie vorher: die gespeicherte Schreibweise behalten.
        else if (feld === 'button_style' && f.value === knopfFarbe(knopfVorher)) eintrag[feld] = knopfVorher;
        else eintrag[feld] = f.value;
      });
      return eintrag;
    });
    try {
      await api('/api/karten/aendern', { json: { name: k.name, aenderungen } });
      toast(`„${k.name}“ gespeichert. Der Bot übernimmt es gleich.`, 'ok');
      _kartenCache = null;
      zeichne('karten', { leise: true });
    } catch (e) { fehler(e); }
  });

  const zurueck = $('#kZuruecksetzen', ziel);
  if (zurueck) zurueck.addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Zurück auf den Stand aus dem Bot?',
      vorschau: '<p>Alle Änderungen an dieser Karte werden verworfen. Der Verlauf bleibt erhalten.</p>',
      knopfText: 'Ja, zurücksetzen',
    });
    if (!ok) return;
    try {
      await api('/api/karten/zuruecksetzen', { json: { name: k.name } });
      toast('Zurückgesetzt.', 'ok');
      _kartenCache = null;
      zeichne('karten');
    } catch (e) { fehler(e); }
  });
}

/* Die Bilder aller Designs einer Karte: Standard, dann Design 2 und 3.
   Ohne Luecken, wie im Bot - Design 3 zaehlt nur, wenn es Design 2 gibt. */
function designBilder(k) {
  const bilder = [k.bild || ''];
  if (k.bild_2) {
    bilder.push(k.bild_2);
    if (k.bild_3) bilder.push(k.bild_3);
  }
  return bilder;
}

/* Kleines Kennzeichen "2 Designs" / "3 Designs" - ohne Designs nichts. */
function designKennzeichen(k) {
  const zahl = designBilder(k).length;
  return zahl > 1 ? `<span class="tag">${zahl} Designs</span>` : '';
}

/* [11, 15] wird zu "11-15", 12 bleibt "12". Umkehrung von schadenAusText. */
function schadenAlsText(wert) {
  if (Array.isArray(wert)) return `${wert[0]}-${wert[1]}`;
  return wert === null || wert === undefined ? '' : String(wert);
}

/* Der kleine Hinweis neben dem Namen. „0-0 Schaden“ sagt niemandem etwas. */
function schadenTag(wert) {
  const [von, bis] = Array.isArray(wert) ? wert : [wert, wert];
  if (!Number(bis) && !Number(von)) return '';
  return `<span class="tag">${esc(von === bis ? von : `${von}–${bis}`)} Schaden</span>`;
}

/* "11-15" wird zu [11, 15], "12" bleibt 12. Die Kartendatei nutzt beides. */
function schadenAusText(text) {
  const roh = String(text || '').trim();
  if (!roh) return '';
  const bereich = roh.match(/^(\d+)\s*(?:-|–|bis)\s*(\d+)$/);
  if (bereich) return [Number(bereich[1]), Number(bereich[2])];
  const zahl = Number(roh);
  return Number.isFinite(zahl) ? zahl : roh;
}

/* Zeigt die Karte so, wie der Bot sie im Discord ausgibt. Hat sie Designs,
   laesst sich oben zwischen Design 1, 2 und 3 umschalten. */
function zeigeVorschau(k) {
  const bilder = designBilder(k);
  dialog({
    titel: 'So sieht die Karte im Discord aus',
    breit: true,
    inhalt: `
      ${bilder.length > 1 ? `<div class="dv-umschalter">
        ${bilder.map((_b, i) => `<button class="btn sm ${i === 0 ? 'primary' : 'ghost'}"
          data-dv-design="${i}">Design ${i + 1}</button>`).join('')}
      </div>` : ''}
      <div class="discord-vorschau">
        <div class="dv-balken"></div>
        <div class="dv-inhalt">
          <div class="dv-titel">${esc(k.name)}</div>
          ${k.beschreibung ? `<div class="dv-text">${esc(k.beschreibung)}</div>` : ''}
          <div class="dv-felder">
            <div><strong>Seltenheit</strong><br>${esc(k.seltenheit || '?')}</div>
            <div><strong>Lebenspunkte</strong><br>${num(k.hp)}</div>
          </div>
          ${k.bild ? `<img class="dv-bild" src="${esc(k.bild)}" alt="">` : ''}
        </div>
      </div>
      <div class="dv-knoepfe">
        ${k.angriffe.map((a) => `
          <span class="dv-knopf dv-${knopfFarbe(a.knopf)}">${esc(a.name)}</span>`).join('')}
      </div>
      <p class="hint" style="margin-top:12px">Die Knöpfe zeigen die eingestellten Farben.
        Im Kampf steht der Standardangriff oben links.</p>`,
    knoepfe: [{ label: 'Schließen', art: 'primary' }],
  });
  if (bilder.length < 2) return;
  const koerper = $('#modalBody');
  $$('[data-dv-design]', koerper).forEach((knopf) => knopf.addEventListener('click', () => {
    const bild = $('.dv-bild', koerper);
    if (bild) {
      bild.hidden = false;
      bild.src = bilder[Number(knopf.dataset.dvDesign)];
    }
    $$('[data-dv-design]', koerper).forEach((b) => {
      b.classList.toggle('primary', b === knopf);
      b.classList.toggle('ghost', b !== knopf);
    });
  }));
}

/* ---------------------------------------------------------------- Testlauf */
/* Der Bot rechnet, die Seite fragt nur nach und zeigt das Ergebnis. Ein Lauf
   dauert Minuten - deshalb Fortschritt und Abbruch wie beim Verlaufs-Scan. */

async function frageTestlauf(k) {
  let moeglich;
  try {
    moeglich = await api('/api/karten/testlauf/moeglichkeiten');
  } catch (e) { return fehler(e); }

  // Angetreten wird immer gegen die Spielerkarten. Ein Held tritt gegen alle
  // anderen an, ein Missionsgegner gegen alle - er ist ja selbst keine.
  const istSchurke = Boolean(k.rolle);
  const helden = (await ladeKarten()).length;
  const gegner = istSchurke ? helden : Math.max(0, helden - 1);
  const standard = moeglich.standard_kaempfe;

  dialog({
    titel: `Testlauf für „${k.name}“`,
    inhalt: `
      <p class="muted">„${esc(k.name)}“ tritt gegen ${istSchurke ? 'alle' : 'alle anderen'}
        ${num(gegner)} ${istSchurke ? 'Heldenkarten' : 'Karten'} an.
        Gerechnet wird im Bot, in kleinen Portionen — er bleibt dabei bedienbar,
        und du musst die Seite nicht offen lassen.</p>
      <div class="form-row" style="margin-top:14px">
        <label class="field"><span>Kämpfe je Paarung</span>
          <select id="tlKaempfe">
            ${moeglich.kampfzahlen.map((z) => `<option value="${z}" ${z === standard ? 'selected' : ''}>
              ${num(z)}${z === standard ? ' (empfohlen)' : ''}</option>`).join('')}
          </select></label>
        <label class="field"><span>Spielweise</span>
          <select id="tlSpielweise">
            ${moeglich.spielweisen.map((s) => `<option value="${esc(s.wert)}"
              ${s.wert === moeglich.standard_spielweise ? 'selected' : ''}>${esc(s.text)}</option>`).join('')}
          </select></label>
      </div>
      ${(moeglich.gelernte_versionen || []).length ? `
        <label class="field" style="margin-top:12px"><span>Womit gerechnet wird</span>
          <select id="tlVersion">
            <option value="0" selected>Standard — die eingebauten Gewichte</option>
            ${moeglich.gelernte_versionen.map((v) => `<option value="${v.id}">
              ${esc(v.name)} — gelernt aus ${num(v.zuege)} Entscheidungen</option>`).join('')}
          </select></label>
        <p class="hint" style="margin-top:6px">Eine Version, die aus echten Kämpfen
          gelernt hat, spielt im Testlauf anders — sie gewichtet Betäuben, Schützen,
          Vorbereiten und Dauerschaden so, wie es die Gewinner getan haben.</p>` : ''}
      <div class="notice" style="margin-top:14px" id="tlUmfang"></div>
      <p class="hint" style="margin-top:10px">Gerechnet wird auf Kopien — an der Karte und
        an der Datenbank ändert der Testlauf nichts.</p>`,
    knoepfe: [
      { label: 'Abbrechen', art: 'ghost' },
      {
        label: 'Testlauf starten',
        art: 'primary',
        run: async (zu) => {
          const versionFeld = $('#tlVersion');
          const koerper = {
            name: k.name,
            kaempfe_je_paarung: Number($('#tlKaempfe').value),
            spielweise: $('#tlSpielweise').value,
            version_id: versionFeld ? Number(versionFeld.value) || 0 : 0,
          };
          zu();
          try {
            const auftrag = await api('/api/karten/testlauf', { json: koerper });
            toast('Testlauf gestartet.', 'ok');
            beobachteAuftrag(auftrag.id, $('#tlStatus'), () => ladeTestlauf(k.name));
          } catch (e) { fehler(e); }
        },
      },
    ],
  });

  const zeigeUmfang = () => {
    const je = Number($('#tlKaempfe').value);
    const gewaehlt = moeglich.spielweisen.find((s) => s.wert === $('#tlSpielweise').value);
    const runden = (gewaehlt && gewaehlt.durchgaenge) || 1;
    $('#tlUmfang').innerHTML = `Das sind <strong>${num(gegner * je * runden)} Kämpfe</strong>
      (${num(gegner)} Paarungen × ${num(je)}${runden > 1 ? ` × ${runden} Durchgänge` : ''}).
      Je nach Auslastung des Servers dauert das einige Minuten.
      Du kannst jederzeit abbrechen.`;
  };
  $('#tlKaempfe').addEventListener('change', zeigeUmfang);
  $('#tlSpielweise').addEventListener('change', zeigeUmfang);
  zeigeUmfang();
}

/* Welcher Lauf gezeigt wird.
   Wer einen Testlauf gleich nach dem Start abbricht, hinterlaesst eine Zeile
   ohne eine einzige fertige Paarung. Die duerfte das letzte richtige Ergebnis
   nicht verdecken - deshalb gewinnt der neueste Lauf, der etwas zu sagen hat. */
function letzterBrauchbarerLauf(laeufe) {
  return (laeufe || []).find((l) => durchgaengeVon(l).some((d) => d.paarungen?.length))
    || (laeufe || [])[0];
}

/* Ein Lauf kann mehrere Durchgaenge haben - einen je Spielweise. */
function durchgaengeVon(lauf) {
  const e = (lauf || {}).ergebnis || {};
  return e.durchgaenge || (e.paarungen ? [e] : []);
}

/* Das Ergebnis eines Testlaufs nachladen. Nur diesen Kasten: Wer waehrend des
   Laufs an der Karte geschrieben hat, verloere sonst alles Ungespeicherte. */
async function ladeTestlauf(name) {
  const kasten = $('#tlErgebnis');
  if (!kasten || kasten.dataset.karte !== name) return;    // inzwischen ist eine andere offen
  try {
    const d = await api(`/api/karten/${encodeURIComponent(name)}/testlaeufe`);
    if (!kasten.isConnected) return;
    kasten.innerHTML = testlaufErgebnis(letzterBrauchbarerLauf(d.laeufe));
    $('#tlStatus').innerHTML = '';
    bindeBeurteilen(kasten);
  } catch (e) { fehler(e); }
}

/* Den Knopf „Von der KI beurteilen lassen" scharf machen.
   Steht in beiden Einzelansichten - Helden wie Schurken. */
function bindeBeurteilen(ziel) {
  const knopf = $('[data-beurteilen]', ziel);
  if (!knopf) return;
  const karte = $('#tlErgebnis').dataset.karte;
  knopf.addEventListener('click', async () => {
    const alt = knopf.textContent;
    knopf.disabled = true;
    knopf.textContent = '🤖 Das Modell denkt nach …';
    try {
      await api(`/api/karten/testlaeufe/${knopf.dataset.beurteilen}/beurteilen`,
                { method: 'POST' });
      toast('Die Beurteilung ist da.', 'ok');
      await ladeTestlauf(karte);
    } catch (e) {
      fehler(e);
      knopf.disabled = false;
      knopf.textContent = alt;
    }
  });
}

/* Das Ergebnis eines Laufs. Ohne Lauf ein Hinweis, sonst je Durchgang
   Einordnung, Kennzahlen und jede einzelne Paarung — und bei zwei
   Durchgaengen oben, was der Unterschied bedeutet. */
/* ------------------------------------------------- Kontrollkampf gegen KI */
/* Ein einzelner Kampf, bei dem das Sprachmodell jeden Zug entscheidet. Er
   dauert Minuten - jeder Zug ist eine Anfrage. Deshalb bewusst kein Knopf
   neben dem Testlauf, sondern ein eigener mit Warnung davor: Wer ihn
   ausloest, soll wissen, worauf er sich einlaesst. */
async function frageKiKampf(k) {
  const [karten, moeglich] = await Promise.all([
    ladeKarten().catch(() => []),
    api('/api/karten/kikampf/moeglichkeiten').catch(() => ({ bereit: false })),
  ]);
  const andere = karten.filter((x) => x.name !== k.name).map((x) => x.name);

  if (!moeglich.bereit) {
    return fehler(new Error(
      moeglich.ki_an === false
        ? 'Die KI-Auswertung ist ausgeschaltet. Der Schalter steht in den '
          + 'Einstellungen unter „KI".'
        : 'Es ist kein Modell für den Kampf ausgewählt. Der Modell-Finder in '
          + 'den Einstellungen sucht eines.'));
  }

  dialog({
    titel: `Kontrollkampf für „${k.name}“`,
    inhalt: `
      <p class="muted">Ein <strong>einzelner</strong> Kampf, bei dem das Sprachmodell
        vor jedem Zug gefragt wird: Hier ist die Lage, welcher Angriff?
        Danach steht im Protokoll, wie es entschieden hat.</p>
      <div class="notice warn" style="margin-top:14px">
        Jeder Zug ist eine Anfrage ans Modell. Der Kampf dauert deshalb
        <strong>Minuten statt Millisekunden</strong>. Gerechnet wird im Bot —
        du kannst die Seite ruhig schließen. Für Zahlen ist der Testlauf da;
        das hier ist zum Zusehen.
      </div>
      <p class="hint" style="margin-top:10px">Modell: <strong>${esc(moeglich.modell || '')}</strong></p>
      <div class="form-row" style="margin-top:14px">
        <label class="field"><span>Gegner</span>
          <select id="kkGegner">
            <option value="">zufällig aus dem Spiel</option>
            ${andere.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join('')}
          </select></label>
        <label class="field"><span>Wie der Gegner spielt</span>
          <select id="kkGegenspieler">
            <option value="optimal" selected>bestmöglich — jeder Zug so gut es geht</option>
            <option value="average">wie Menschen, mit Fehlern</option>
          </select></label>
      </div>
      <p class="hint" style="margin-top:10px">Antwortet das Modell nicht oder unsinnig,
        entscheidet die eingebaute Bewertung — der Kampf läuft immer zu Ende, und wie
        oft ausgewichen wurde, steht hinterher dabei.</p>`,
    knoepfe: [
      { label: 'Abbrechen', art: 'ghost' },
      {
        label: 'Kampf starten',
        art: 'primary',
        run: async (zu) => {
          const koerper = {
            name: k.name,
            gegner: $('#kkGegner').value,
            gegenspieler: $('#kkGegenspieler').value,
          };
          zu();
          try {
            const auftrag = await api('/api/karten/kikampf', { json: koerper });
            toast('Kontrollkampf gestartet.', 'ok');
            beobachteAuftrag(auftrag.id, $('#tlStatus'), (job) => {
              // Der Kontrollkampf hinterlaesst kein gespeichertes Ergebnis wie
              // der Testlauf - sein Protokoll steckt im Auftrag selbst.
              const kasten = $('#kkErgebnis');
              if (kasten && job.result) kasten.innerHTML = kiKampfErgebnis(job.result);
            });
          } catch (err) { fehler(err); }
        },
      },
    ],
  });
}

function kiKampfErgebnis(e) {
  const ausgang = e.abgebrochen ? 'abgebrochen'
    : (e.unentschieden ? 'unentschieden' : (e.gewonnen ? 'gewonnen' : 'verloren'));
  return `
    <div class="panel" style="margin-bottom:14px">
      <div class="panel-head"><h3>🤖 Kontrollkampf</h3>
        <p class="muted">${esc(e.karte)} gegen ${esc(e.gegner)} — ${ausgang}
          nach ${num(e.runden)} ${e.runden === 1 ? 'Zug' : 'Zügen'}.</p>
      </div>
      <div class="notice ${e.ausgewichen ? 'warn' : 'ok'}" style="margin-bottom:14px">
        ${esc(e.einordnung)}
      </div>
      <div class="bar-row"><span class="name">Modell</span>
        <span class="val">${esc(e.modell || '')}</span></div>
      <div class="bar-row"><span class="name">Gefragt</span>
        <span class="val">${num(e.gefragt)} Züge</span></div>
      <div class="bar-row"><span class="name">Ohne brauchbare Antwort</span>
        <span class="val">${num(e.ausgewichen)}</span></div>
      <div class="bar-row"><span class="name">Gerechnet in</span>
        <span class="val">${num(Math.round(e.dauer_s))} Sekunden</span></div>

      <h4>Protokoll</h4>
      ${(e.protokoll || []).map((z) => `
        <details class="info-row">
          <summary><strong>Zug ${z.runde}</strong>
            <span>${esc(z.gewaehlt_name)}</span>
            ${z.ausgewichen ? '<span class="tag">ausgewichen</span>' : ''}
            <span class="muted rechts">${z.sekunden} s</span></summary>
          <div class="why">
            <p>${esc(z.lage.eigene_karte)} ${z.lage.eigene_hp}/${z.lage.eigene_max_hp}
               gegen ${esc(z.lage.gegner_karte)} ${z.lage.gegner_hp}/${z.lage.gegner_max_hp}</p>
            <p>Zur Wahl standen: ${z.lage.angriffe.map((a) => esc(a.name)).join(', ')}</p>
            ${z.antwort ? `<p><strong>Antwort:</strong> ${esc(z.antwort)}</p>` : ''}
            ${z.grund ? `<p class="hint">${esc(z.grund)}</p>` : ''}
          </div>
        </details>`).join('')}
    </div>`;
}

function testlaufErgebnis(lauf) {
  if (!lauf) {
    return leer('Für diese Karte gab es noch keinen Testlauf. Der Knopf oben startet einen.', '⚔');
  }
  if (lauf.status === 'running') {
    return `<div class="notice">Ein Testlauf läuft gerade — der Fortschritt erscheint oben.</div>`;
  }
  if (lauf.status === 'failed') {
    return `<div class="notice bad"><strong>Der letzte Testlauf ist fehlgeschlagen.</strong>
      ${lauf.error ? `<br>${esc(lauf.error)}` : ''}</div>`;
  }

  const e = lauf.ergebnis || {};
  const durchgaenge = durchgaengeVon(lauf);
  const karte = e.karte || lauf.karten_name;
  const mehrere = durchgaenge.length > 1;

  return `
    ${lauf.status === 'cancelled' ? `<div class="notice warn" style="margin-bottom:14px">
      Dieser Lauf wurde abgebrochen. Ausgewertet ist nur, was bis dahin fertig war.</div>` : ''}

    ${e.vergleich ? `<div class="notice" style="margin-bottom:14px">
      <strong>Bestmöglich gegen menschliches Spiel</strong><br>${esc(e.vergleich.text)}</div>` : ''}

    ${lauf.ki_text ? `<div class="notice ok" style="margin-bottom:14px">
      <strong>🤖 Beurteilung der KI</strong><br>${esc(lauf.ki_text)}
      <div class="hint" style="margin-top:8px">${esc(lauf.ki_modell || '')}${
        lauf.ki_am ? ` · ${esc(zeitpunkt(lauf.ki_am))}` : ''}</div></div>`
    : `<div style="margin-bottom:14px">
        <button class="btn sm" data-beurteilen="${lauf.id}">🤖 Von der KI beurteilen lassen</button>
        <span class="hint" style="margin-left:10px">Das Sprachmodell sagt in Worten,
          woran es liegt und was zu ändern wäre.</span>
      </div>`}

    ${durchgaenge.map((d) => testlaufDurchgang(d, karte, mehrere)).join('')}

    <p class="hint" style="margin-top:12px">
      ${esc(zeitpunkt(lauf.finished_at || lauf.started_at))}
      ${e.dauer_s ? ` · gerechnet in ${num(Math.round(e.dauer_s))} Sekunden` : ''}
      ${e.seed ? ` · Startwert ${e.seed}` : ''}
      ${e.gewichte && Object.keys(e.gewichte).length
        ? ' · gerechnet mit gelernten Gewichten' : ''}</p>`;
}

/* Ein einzelner Durchgang: eine Spielweise, alle Gegner. */
function testlaufDurchgang(d, karte, mitUeberschrift) {
  const ordnung = d.einordnung || {};
  const paarungen = d.paarungen || [];

  return `
    ${mitUeberschrift ? `<h4 class="tl-titel">${esc(TL_SPIELWEISEN[d.spielweise] || d.spielweise)}</h4>` : ''}

    ${ordnung.stufe ? `<div class="notice ${esc(ordnung.art || '')}">
      <strong>Einordnung: ${esc(ordnung.stufe)}</strong><br>${esc(ordnung.text)}</div>` : ''}

    <div class="grid cols-4" style="margin-top:14px">
      ${stat('Siegquote', `${num(d.siegquote ?? 0)} %`,
             `${num(d.siege)} Siege, ${num(d.niederlagen)} Niederlagen`,
             (d.siegquote ?? 0) >= 43 && (d.siegquote ?? 0) <= 57 ? 'good' : '')}
      ${stat('Kämpfe', num(d.kaempfe),
             `${num(paarungen.length)} Gegner × ${num(d.kaempfe_je_paarung)}`)}
      ${stat('Ø Runden', num(d.runden_schnitt ?? 0), 'je Kampf, beide Seiten zusammen')}
      ${stat('Unentschieden', num(d.unentschieden),
             d.unentschieden ? 'Kämpfe ohne Sieger' : 'keine')}
    </div>

    ${paarungen.length ? `<details class="info-row" ${mitUeberschrift ? '' : 'open'} style="margin-top:14px">
      <summary><strong>Alle ${num(paarungen.length)} Paarungen</strong>
        <span class="muted rechts">schwerste Gegner zuerst</span></summary>
      <div class="why">
        ${paarungen.map((p) => `
          <div class="tl-paar">
            <span class="tl-gegner">${esc(p.gegner)}</span>
            <div class="progress tl-balken ${p.siegquote >= 80 ? 'gut' : p.siegquote <= 20 ? 'schlecht' : ''}">
              <i style="width:${Math.max(0, Math.min(100, p.siegquote))}%"></i></div>
            <span class="tl-quote">${num(p.siegquote)} %</span>
            <span class="tl-runden muted">${num(p.runden_schnitt)} R.</span>
          </div>`).join('')}
        <p class="hint" style="margin-top:10px">Der Balken zeigt, wie oft „${esc(karte)}“
          gegen diesen Gegner gewinnt. 50 % heißt: ausgeglichen.</p>
      </div>
    </details>` : ''}`;
}

const TL_SPIELWEISEN = { optimal: 'Bestmöglich gespielt', average: 'Wie Menschen, mit Fehlern' };

RENDER.statistik = async (ziel) => {
  const zeitraum = STATE.zeitraum;
  const d = await api(`/api/statistics?range=${zeitraum}`);
  const bereiche = { today: 'Heute', '7d': '7 Tage', '30d': '30 Tage', '90d': '90 Tage', all: 'Gesamt' };

  const m = d.mitschrift || {};
  const laufend = (d.laufende_sitzungen || []).reduce((s, z) => s + (z.anzahl || 0), 0);

  ziel.innerHTML = `
    <div class="panel">
      <div class="panel-head"><h2>Zeitraum</h2>
        <div class="spacer"></div>
        ${umschalter('zeit', zeitraum, Object.entries(bereiche))}
      </div>

      <div class="grid cols-4" style="margin-top:4px">
        ${stat('Kämpfe', num(d.kaempfe_gesamt), `${num(d.angriffe_gesamt)} Angriffe`)}
        ${stat('Aktive Spieler', num(d.aktive_spieler), `${num(d.ereignisse_gesamt)} Ereignisse,
          ${num(d.daily_24h)} Tagesbelohnungen in 24 Std.`)}
        ${stat('Läuft gerade', num(laufend),
               laufend ? (d.laufende_sitzungen || []).map((z) => `${z.anzahl}× ${z.name}`).join(', ')
                       : 'kein offener Kampf')}
        ${m.zuege ? stat('Ø Bedenkzeit', `${num(m.bedenkzeit_schnitt_s)} s`,
                         `aus ${num(m.zuege)} mitgeschriebenen Zügen`)
                  : stat('Ø Bedenkzeit', '—', 'Mitschrift ist aus')}
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Verlauf</h3>
        <p class="muted">Ereignisse je Tag — daran sieht man, ob etwas läuft.</p></div>
      ${(d.pro_tag || []).some((t) => t.anzahl) ? tagesSaeulen(d.pro_tag)
        : leer('Für diesen Zeitraum gibt es noch nichts.')}
    </div>

    <div class="grid cols-2">
      ${liste('Beliebteste Helden', d.top_helden, 'name', 'count')}
      <div class="panel">
        <div class="panel-head"><h3>Siegquote je Held</h3>
          <p class="muted">Nur Helden mit mindestens 3 Kämpfen.</p></div>
        ${d.siegquote.length ? d.siegquote.map((s) => `
          <div class="bar-row">
            <span class="name">${esc(s.held)}</span>
            <span class="val">${s.quote} % (${s.siege}/${s.kaempfe})</span>
            <span class="track"><span class="fill" style="width:${s.quote}%"></span></span>
          </div>`).join('') : leer('Noch keine Kämpfe ausgewertet.')}
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Aktivität nach Uhrzeit</h3></div>
      ${d.pro_stunde.some((s) => s.anzahl)
        ? saeulen(d.pro_stunde.map((s) => ({ text: String(Number(s.stunde.slice(0, 2))), titel: `${s.stunde} Uhr`, wert: s.anzahl })))
        : leer('Noch keine Aktivität aufgezeichnet.')}
    </div>

    <div class="grid cols-2">
      ${bestenliste('Aktivste Spieler', d.aktivste, 'In diesem Zeitraum war niemand aktiv.')}
      <div class="panel">
        <div class="panel-head"><h3>Anfragen und Rückmeldungen</h3>
          <p class="muted">Was aus Herausforderungen, Missionen und Einladungen geworden ist.</p></div>
        ${[['Kampfanfragen', d.anfragen.kaempfe], ['Missionen', d.anfragen.missionen],
           ['Einladungen', d.anfragen.einladungen]].map(([name, zeilen]) => zeile(
             `<strong>${name}</strong><div class="tags" style="margin-top:6px">${zeilen.length
               ? zeilen.map((z) => `<span class="tag">${esc(statusText(z.status))}: ${num(z.anzahl)}</span>`).join('')
               : '<span class="muted">keine</span>'}</div>`)).join('')}
        ${zeile(`<strong>Nach dem Kampf</strong><div class="tags" style="margin-top:6px">
          <span class="tag ${d.rueckmeldungen.fehler ? 'bad' : ''}">Fehler gemeldet: ${num(d.rueckmeldungen.fehler)}</span>
          <span class="tag">alles in Ordnung: ${num(d.rueckmeldungen.kein_fehler)}</span></div>`)}
      </div>
    </div>

    <details class="info-row" data-merke="mehr">
      <summary><strong>Mehr Zahlen</strong>
        <span class="muted rechts">Befehle, Angriffe, Karten, Teams, Werbung</span></summary>
      <div class="why">
        <div class="grid cols-2" style="margin-top:8px">
          ${liste('Meistgenutzte Befehle', d.top_befehle, 'name', 'count', 'Noch keine Befehle aufgezeichnet.')}
          ${liste('Häufigste Züge', d.top_zuege, 'name', 'count')}
          ${liste('Meistbesessene Karten', d.top_karten, 'karten_name', 'anzahl')}
          ${bestenliste('Wer wirbt am meisten', (d.top_einlader || []).map((e) => ({
            user_id: e.user_id, wert: e.anzahl })),
            'Noch hat niemand jemanden geworben.')}
          ${(d.kampfarten || []).length ? liste('Kampfarten', d.kampfarten, 'name', 'anzahl') : ''}
          ${liste('Größe der Teams', d.teamgroessen, 'name', 'anzahl', 'Noch hat niemand ein Team aufgestellt.')}
          ${liste('Arten von Ereignissen', d.ereignistypen.map((e) => ({ ...e, name: ereignisText(e.name) })), 'name', 'count')}
        </div>
      </div>
    </details>`;

  $$('[data-zeit]', ziel).forEach((b) =>
    b.addEventListener('click', () => { STATE.zeitraum = b.dataset.zeit; zeichne('statistik', { leise: true }); }));
};

function liste(titel, zeilen, schluessel, wertSchluessel, leerText = 'Noch keine Daten.') {
  return `<div class="panel"><div class="panel-head"><h3>${esc(titel)}</h3></div>
    ${zeilen.length ? balkenZeilen(zeilen, schluessel, wertSchluessel) : leer(leerText)}
  </div>`;
}

function balkenZeilen(zeilen, schluessel, wertSchluessel) {
  const max = Math.max(1, ...zeilen.map((z) => Number(z[wertSchluessel]) || 0));
  return zeilen.slice(0, 12).map((z) => `
    <div class="bar-row">
      <span class="name">${esc(z[schluessel])}</span>
      <span class="val">${num(z[wertSchluessel])}</span>
      <span class="track"><span class="fill" style="width:${(Number(z[wertSchluessel]) || 0) / max * 100}%"></span></span>
    </div>`).join('');
}

/* Säulen nebeneinander. Beschriftet wird nur jede so-und-so-vielte, damit die
   Schrift auch auf dem Handy nicht ineinanderläuft. */
function saeulen(zeilen) {
  const max = Math.max(1, ...zeilen.map((z) => z.wert));
  const schritt = Math.ceil(zeilen.length / 8);
  return `<div class="saeulen ${zeilen.length > 60 ? 'dicht' : ''}">
    ${zeilen.map((z, i) => `<div class="saeule" title="${esc(z.titel)}: ${num(z.wert)}">
      <i style="height:${z.wert / max * 100}%"></i>${i % schritt ? '' : `<span>${esc(z.text)}</span>`}</div>`).join('')}
  </div>`;
}

/* Verlauf je Tag. Tage ohne Ereignis kommen vom Server gar nicht mit - ohne
   sie stünden der 3. und der 17. direkt nebeneinander, als wäre nichts
   dazwischen gewesen. */
function tagesSaeulen(tage) {
  const anzahl = new Map(tage.map((t) => [t.tag, t.anzahl]));
  const zeilen = [];
  const ende = new Date(`${tage[tage.length - 1].tag}T12:00:00Z`);
  for (const t = new Date(`${tage[0].tag}T12:00:00Z`); t <= ende; t.setUTCDate(t.getUTCDate() + 1)) {
    const tag = t.toISOString().slice(0, 10);
    const [jahr, monat, nummer] = tag.split('-').map(Number);
    zeilen.push({ text: `${nummer}.${monat}.`, titel: `${nummer}.${monat}.${jahr}`, wert: anzahl.get(tag) || 0 });
  }
  return saeulen(zeilen);
}

/* -------------------------------------------------------- Rollen (Bereich) */
RENDER.rollen = async (ziel) => {
  if (!STATE.guildId) { ziel.innerHTML = keinServerHinweis(); return; }
  const gid = STATE.guildId;
  const [rollenInfo, mitgliederInfo] = await Promise.all([
    api(`/api/discord/${gid}/roles`),
    api(`/api/discord/${gid}/members?limit=2000`),
  ]);
  const mitglieder = mitgliederInfo.mitglieder || [];
  const rollen = rollenInfo.roles || [];
  const vergebbar = rollen.filter((r) => r.manageable);
  // Die Rollen sind ohnehin da - also im Verlauf den Namen zeigen statt der
  // Nummer. Nur wenn eine Rolle inzwischen geloescht wurde, bleibt die ID.
  merkeRollen(rollen);
  setzeQuelle('rolle', rollen.map((r) => ({ id: r.id, name: r.name,
    unter: r.manageable ? '' : 'kann der Bot nicht setzen' })));
  setzeQuelle('mitglied', mitglieder.map((m) => {
    const u = m.user || {};
    return { id: u.id, name: m.nick || u.global_name || u.username || u.id };
  }));

  ziel.innerHTML = `
    ${!rollenInfo.bot_may_manage_roles ? `<div class="notice bad" style="margin-bottom:20px">
      <strong>Dem Bot fehlt das Recht „Rollen verwalten“ auf diesem Server.</strong><br>
      Solange das so ist, kann hier keine Rolle vergeben werden. Du kannst es in den
      Servereinstellungen von Discord bei der Rolle des Bots ergänzen.</div>` : ''}

    <div class="panel">
      <div class="panel-head"><h2>Rollen vergeben</h2>
        <p class="muted">${vergebbar.length} von ${rollen.length} Rollen darf der Bot setzen.
          Grau bedeutet: Discord lässt es nicht zu — der Grund steht dabei.</p></div>

      <div class="grid cols-2">
        <div>
          <h3>1. Wer</h3>
          <label class="field" style="margin:10px 0">
            <span>Mitglieder suchen</span>
            ${auswahlFeld('mSuche', 'Name oder ID', 'mitglied', { filter: true })}
          </label>
          <div class="pick-list" id="mListe"></div>
          <p class="hint" id="mGewaehlt" style="margin-top:8px"></p>
          <label class="field" style="margin-top:12px">
            <span>Oder alle Mitglieder einer bestehenden Rolle</span>
            <select id="vonRolle">
              <option value="">— keine Übernahme —</option>
              ${rollen.map((r) => `<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('')}
            </select>
          </label>
        </div>

        <div>
          <h3>2. Welche Rolle</h3>
          <label class="field" style="margin:10px 0">
            <span>Rollen suchen</span>${auswahlFeld('rSuche', 'Rollenname', 'rolle', { filter: true })}
          </label>
          <div class="pick-list" id="rListe"></div>
          <p class="hint" id="rGewaehlt" style="margin-top:8px"></p>
        </div>
      </div>

      <h3 style="margin-top:20px">3. Was soll passieren</h3>
      <div class="form-row" style="margin-top:10px">
        <label class="field"><span>Aktion</span>
          <select id="rAktion"><option value="add">Rolle geben</option>
            <option value="remove">Rolle wegnehmen</option></select></label>
        <label class="field"><span>Läuft ab nach (Minuten, optional)</span>
          <input id="rAblauf" type="number" min="1" placeholder="leer = dauerhaft"></label>
        <label class="field"><span>Grund (steht im Discord-Protokoll)</span>
          <input id="rGrund" value="Über Kartenbot Web"></label>
      </div>
      <div class="form-actions">
        <button class="btn" id="rProbe">Trockenlauf — nur zeigen</button>
        <button class="btn primary" id="rLos">Ausführen</button>
      </div>
      <div id="rErgebnis" style="margin-top:16px"></div>
      <div id="rAuftrag" style="margin-top:12px"></div>
    </div>

    <div class="grid cols-2">
      <div class="panel">
        <div class="panel-head"><h3>Rangordnung</h3>
          <p class="muted">Der Bot steht auf Platz ${rollenInfo.bot_top_position}.</p></div>
        <div class="pick-list">
          ${rollen.map((r) => `
            <div class="pick nur-lesen ${r.manageable ? '' : 'blocked'}" title="${esc(r.blocked_reason || 'Der Bot darf diese Rolle vergeben.')}">
              ${rollenPunkt(r)}
              <span class="pick-main"><span class="pick-name">${esc(r.name)}</span>
                <span class="pick-sub">${r.manageable ? 'vergebbar' : esc(r.blocked_reason || '')}</span></span>
            </div>`).join('')}
        </div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Rechte einer Person prüfen</h3>
          <p class="muted">Was darf jemand auf diesem Server wirklich?</p></div>
        <div class="form-row">
          <label class="field"><span>Name oder Discord-ID</span>
            ${personenFeld('permId')}</label>
          <div class="neben-feld"><button class="btn" id="permGo">Prüfen</button></div>
        </div>
        <div id="permOut" style="margin-top:14px"></div>
      </div>
    </div>

    <div class="panel" id="verlaufPanel">
      <div class="panel-head"><h3>Rollen-Verlauf</h3>
        <p class="muted">Wer hat wann welche Rolle bekommen — auch von der Website aus.</p></div>
      <div id="verlaufListe"><div class="skeleton"></div></div>
    </div>`;

  // --- Mitglieder- und Rollenauswahl ---
  // Die Häkchen stehen hier und nicht nur in der Liste: Beim Suchen wird sie
  // neu gezeichnet, und wer drei Leute nacheinander sucht, will am Ende drei.
  const gewaehlt = { mPick: new Set(), rPick: new Set() };
  const zeigeAuswahl = () => {
    [['mPick', '#mGewaehlt', 'Person', 'Personen'], ['rPick', '#rGewaehlt', 'Rolle', 'Rollen']]
      .forEach(([art, feld, eins, viele]) => {
        const n = gewaehlt[art].size;
        $(feld, ziel).innerHTML = n
          ? `${n} ${n === 1 ? eins : viele} ausgewählt <button class="link-btn klein" data-leeren="${art}">Auswahl aufheben</button>`
          : `Noch keine ${eins} ausgewählt.`;
      });
    $$('[data-leeren]', ziel).forEach((b) => b.addEventListener('click', () => {
      gewaehlt[b.dataset.leeren].clear();
      zeichneMitglieder();
      zeichneRollen();
      zeigeAuswahl();
    }));
  };
  ['#mListe', '#rListe'].forEach((liste) => $(liste, ziel).addEventListener('change', (e) => {
    const art = e.target.className;
    if (!gewaehlt[art]) return;
    if (e.target.checked) gewaehlt[art].add(e.target.value);
    else gewaehlt[art].delete(e.target.value);
    zeigeAuswahl();
  }));

  const zeichneMitglieder = () => {
    const suche = $('#mSuche', ziel).value.trim().toLowerCase();
    const treffer = mitglieder.filter((m) => {
      if (!suche) return true;
      const u = m.user || {};
      return `${u.username || ''} ${u.global_name || ''} ${m.nick || ''} ${u.id}`.toLowerCase().includes(suche);
    }).slice(0, 300);
    $('#mListe', ziel).innerHTML = treffer.length ? treffer.map((m) => {
      const u = m.user || {};
      const name = m.nick || u.global_name || u.username || u.id;
      return `<label class="pick"><input type="checkbox" class="mPick" value="${esc(u.id)}"
          ${gewaehlt.mPick.has(u.id) ? 'checked' : ''}>
        <span class="pick-main"><span class="pick-name">${esc(name)}</span>
        <span class="pick-sub mono">${esc(u.id)}</span></span></label>`;
    }).join('') : `<p class="muted" style="padding:12px">Niemand gefunden.</p>`;
  };
  const zeichneRollen = () => {
    const suche = $('#rSuche', ziel).value.trim().toLowerCase();
    const treffer = rollen.filter((r) => !suche || r.name.toLowerCase().includes(suche));
    $('#rListe', ziel).innerHTML = treffer.map((r) => `
      <label class="pick ${r.manageable ? '' : 'blocked'}" title="${esc(r.blocked_reason || '')}">
        <input type="checkbox" class="rPick" value="${esc(r.id)}" ${r.manageable ? '' : 'disabled'}
          ${gewaehlt.rPick.has(r.id) ? 'checked' : ''}>
        ${rollenPunkt(r)}
        <span class="pick-main"><span class="pick-name">${esc(r.name)}</span>
          ${r.manageable ? '' : `<span class="pick-sub">${esc(r.blocked_reason || '')}</span>`}</span>
      </label>`).join('') || '<p class="muted" style="padding:12px">Keine Rolle gefunden.</p>';
  };
  $('#mSuche', ziel).addEventListener('input', zeichneMitglieder);
  $('#rSuche', ziel).addEventListener('input', zeichneRollen);
  zeichneMitglieder();
  zeichneRollen();
  zeigeAuswahl();

  const sammle = () => ({
    guild_id: gid,
    user_ids: [...gewaehlt.mPick],
    role_ids: [...gewaehlt.rPick],
    action: $('#rAktion', ziel).value,
    reason: $('#rGrund', ziel).value || 'Über Kartenbot Web',
    from_role_id: $('#vonRolle', ziel).value || null,
    expires_in_minutes: parseInt($('#rAblauf', ziel).value, 10) || null,
  });

  const zeigeErgebnis = (d) => {
    const z = d.zusammenfassung;
    // Nur im Modus „Direkt“: Dort meldet Discord sofort, was geklappt hat.
    const offen = d.fehlgeschlagen || [];
    const geschafft = d.ausgefuehrt === undefined ? '' : `${num(d.ausgefuehrt)} von `;
    $('#rErgebnis', ziel).innerHTML = `
      <div class="notice ${d.trockenlauf ? '' : offen.length ? 'warn' : 'ok'}">
        <strong>${d.trockenlauf ? 'Vorschau — es wurde nichts verändert.' : 'Ausgeführt.'}</strong><br>
        ${geschafft}${anzahl(z.aenderungen, 'Änderung', 'Änderungen')} bei
        ${anzahl(z.mitglieder, 'Mitglied', 'Mitgliedern')} und ${anzahl(z.rollen, 'Rolle', 'Rollen')}.
        ${nichtGeklapptText(offen)}
        ${z.ohne_wirkung ? `<br>${num(z.ohne_wirkung)} ohne Wirkung, weil es schon so ist.` : ''}
        ${d.hinweis ? `<br>${esc(d.hinweis)}` : ''}
      </div>
      ${z.abgelehnte_rollen.length ? `<div class="notice warn" style="margin-top:10px">
        <strong>Abgelehnte Rollen:</strong><br>
        ${z.abgelehnte_rollen.map((r) => `• ${esc(r.name || r.role_id)}: ${esc(r.grund)}`).join('<br>')}
      </div>` : ''}
      ${d.vorschau && d.vorschau.length ? `<div class="table-wrap" style="margin-top:12px">
        <table><thead><tr><th>Mitglied</th><th>Rolle</th><th>Ergebnis</th></tr></thead><tbody>
        ${d.vorschau.slice(0, 200).map((v) => `<tr><td>${esc(v.name)}</td><td>${esc(v.role_name)}</td>
          <td>${zustandsText(v.zustand)}</td></tr>`).join('')}
        </tbody></table></div>` : ''}`;
    $('#rAuftrag', ziel).innerHTML = '';
    if (offen.length) meldeNichtGeklappt(offen);
    if (d.auftrag) beobachteAuftrag(d.auftrag.id, $('#rAuftrag', ziel), () => ladeVerlauf());
  };

  // Ohne Auswahl fragt die Seite nach, statt eine leere Vorschau zu zeigen.
  const vollstaendig = (daten) => {
    if (!daten.role_ids.length) { toast('Bitte mindestens eine Rolle auswählen.', 'bad'); return false; }
    if (!daten.user_ids.length && !daten.from_role_id) {
      toast('Bitte Mitglieder auswählen oder eine Rolle zum Übernehmen wählen.', 'bad');
      return false;
    }
    return true;
  };

  $('#rProbe', ziel).addEventListener('click', async () => {
    if (!vollstaendig(sammle())) return;
    try { zeigeErgebnis(await api('/api/roles/apply', { json: { ...sammle(), dry_run: true } })); }
    catch (e) { fehler(e); }
  });

  $('#rLos', ziel).addEventListener('click', (e) => gesperrt(e.currentTarget, async () => {
    const daten = sammle();
    if (!vollstaendig(daten)) return;
    let probe;
    try { probe = await api('/api/roles/apply', { json: { ...daten, dry_run: true } }); }
    catch (e) { return fehler(e); }

    const z = probe.zusammenfassung;
    if (!z.aenderungen) { zeigeErgebnis(probe); return toast('Es gäbe nichts zu tun.', ''); }

    const ok = await bestaetige({
      titel: daten.action === 'add' ? 'Rollen wirklich vergeben?' : 'Rollen wirklich entziehen?',
      warnung: 'Rollen können Rechte auf dem Server verändern. Bitte kurz prüfen.',
      vorschau: `<div class="notice"><strong>${anzahl(z.aenderungen, 'Änderung', 'Änderungen')}</strong> bei
        ${anzahl(z.mitglieder, 'Mitglied', 'Mitgliedern')}.${z.ohne_wirkung
          ? ` ${num(z.ohne_wirkung)} ${z.ohne_wirkung === 1 ? 'bleibt' : 'bleiben'} unberührt.` : ''}</div>
        <div class="table-wrap" style="margin-top:12px;max-height:280px;overflow-y:auto">
        <table><thead><tr><th>Mitglied</th><th>Rolle</th><th>Ergebnis</th></tr></thead><tbody>
        ${probe.vorschau.filter((v) => v.zustand.startsWith('wird')).slice(0, 100)
          .map((v) => `<tr><td>${esc(v.name)}</td><td>${esc(v.role_name)}</td>
            <td>${zustandsText(v.zustand)}</td></tr>`).join('')}
        </tbody></table></div>`,
      knopfText: 'Ja, ausführen',
    });
    if (!ok) return;

    try {
      zeigeErgebnis(await api('/api/roles/apply', { json: daten }));
      ladeVerlauf();
    } catch (e) { fehler(e); }
  }));

  $('#permId', ziel).addEventListener('keydown', (e) => {
    const vorschlaege = e.target.closest('[data-pfeld]').querySelector('.pfeld-liste');
    if (e.key === 'Enter' && vorschlaege.hidden) $('#permGo', ziel).click();
  });
  $('#permGo', ziel).addEventListener('click', async () => {
    const id = personWert($('#permId', ziel));
    if (!id) return;
    const box = $('#permOut', ziel);
    box.innerHTML = '<div class="skeleton"></div>';
    try {
      const p = await api(`/api/discord/${gid}/permissions/${encodeURIComponent(id)}`);
      box.innerHTML = `
        <p><strong>${esc(p.name)}</strong>${p.ist_administrator ? ' <span class="tag warn">Administrator</span>' : ''}</p>
        <p class="muted" style="font-size:.84rem">Beigetreten: ${zeitpunkt(p.beigetreten_am)}
          ${p.in_auszeit_bis ? ` · in Auszeit bis ${zeitpunkt(p.in_auszeit_bis)}` : ''}</p>
        <div class="tags" style="margin:12px 0">${p.rollen.map((r) => `<span class="tag">${esc(r.name)}</span>`).join('')}</div>
        <div class="tags">${p.rechte.filter((r) => r.aktiv).map((r) =>
          `<span class="tag ok" title="${esc(r.grund || '')}">${esc(r.name)}</span>`).join('')}</div>`;
    } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  });

  const ladeVerlauf = async () => {
    try {
      const d = await api(`/api/roles/${gid}/history?limit=60`);
      $('#verlaufListe', ziel).innerHTML = d.verlauf.length ? d.verlauf.map((v) => `
        ${zeile(`${person(v.user_id)} ${v.action === 'add' ? 'bekam' : 'verlor'} ${rollenName(v.role_id)}
          ${v.actor ? `<span class="muted">durch ${esc(v.actor)}</span>` : ''}`,
          `<span class="muted">${zeitpunkt(v.created_at)}</span>`)}`).join('')
        : leer('Über diese Website wurde hier noch keine Rolle vergeben.');
      ladeNamenNach(d.verlauf.map((v) => v.user_id));
    } catch (e) { $('#verlaufListe', ziel).innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };
  ladeVerlauf();
};

/** Ehrlicher Hinweis: unterscheidet „nichts ausgewählt" von „gar nichts da". */
function keinServerHinweis() {
  if (STATE.guilds.length) {
    return `<div class="notice warn">Bitte wähle oben rechts einen Server aus.</div>`;
  }
  return `<div class="notice warn">
    <strong>Es ist kein Discord-Server erreichbar.</strong><br>
    Dieser Bereich spricht direkt mit Discord und braucht dafür den Bot-Token.
    Trage <span class="mono">BOT_TOKEN</span> in die Datei <span class="mono">web/.env</span> ein
    und starte den Dienst neu. Alle anderen Bereiche funktionieren auch ohne.
  </div>`;
}

/* „1 Änderung", „3 Änderungen". */
function anzahl(n, eins, viele) { return `${num(n)} ${n === 1 ? eins : viele}`; }

/* Farbe 0 heißt bei Discord „keine Farbe“. Schwarz wäre im Dunkeln unsichtbar. */
function rollenPunkt(r) {
  const farbe = r.color ? `#${r.color.toString(16).padStart(6, '0')}` : 'var(--muted)';
  return `<span class="role-dot" style="background:${farbe}"></span>`;
}

function zustandsText(zustand) {
  return {
    wird_gesetzt: '<span class="tag ok">wird gesetzt</span>',
    wird_entfernt: '<span class="tag warn">wird entfernt</span>',
    hatte_schon: '<span class="tag">hat sie schon</span>',
    hatte_nicht: '<span class="tag">hat sie gar nicht</span>',
  }[zustand] || esc(zustand);
}

/* ----------------------------------------------------------------- Analyse */
const SCAN_ZEITRAEUME = {
  none: 'gar nichts', '3m': 'letzte 3 Monate', '6m': 'letzte 6 Monate',
  '1y': 'letztes Jahr', all: 'alles',
};

RENDER.analyse = async (ziel) => {
  if (!STATE.guildId) { ziel.innerHTML = keinServerHinweis(); return; }
  const gid = STATE.guildId;
  const [kanalInfo, laeufe, profile] = await Promise.all([
    api(`/api/discord/${gid}/channels`),
    api(`/api/scan/${gid}/runs`),
    api(`/api/scan/${gid}/profiles?limit=1000`),
  ]);
  const kanaele = kanalInfo.kanaele || [];
  merkeKanaele(kanaele);
  setzeQuelle('frei', profile.profile.map((p) => ({
    id: p.user_id,
    name: (p.stats && p.stats.name) || STATE.namen[p.user_id] || p.user_id,
    unter: (p.tags || []).map((t) => t.label || t).join(', '),
  })));

  ziel.innerHTML = `
    <div class="panel">
      <div class="panel-head"><h2>Verlauf auswerten</h2>
        <p class="muted">Der Bot liest die gewählten Kanäle und leitet daraus ab, wer wie unterwegs ist.
          <strong>Nachrichtentexte werden dabei nie gespeichert</strong> — nur Zahlen und Einordnungen.</p></div>

      <div class="grid cols-2">
        <div>
          <h3>Kanäle</h3>
          <div class="umschalter" style="margin:10px 0">
            <button class="btn sm ghost" id="kAlle">Alle</button>
            <button class="btn sm ghost" id="kKeine">Keine</button>
          </div>
          <div class="pick-list">
            ${kanaele.map((c) => `<label class="pick">
              <input type="checkbox" class="cPick" value="${esc(c.id)}">
              <span class="pick-main"><span class="pick-name">#${esc(c.name)}</span></span></label>`).join('')}
          </div>
        </div>
        <div>
          <h3>Zeitraum</h3>
          <div class="pick-list" style="margin-top:10px" role="radiogroup" aria-label="Zeitraum">
            ${Object.entries(SCAN_ZEITRAEUME).map(([k, l]) => `
              <label class="pick"><input type="radio" name="zeitraum" value="${k}"
                ${k === '3m' ? 'checked' : ''}>
                <span class="pick-main"><span class="pick-name">${l}</span></span></label>`).join('')}
          </div>
          <label class="field schalter" style="margin-top:16px">
            <input type="checkbox" id="kiAn">
            <span>Zusätzlich mit KI einschätzen</span>
            <span class="hint">Nur wirksam, wenn die KI in den Einstellungen erlaubt ist.</span>
          </label>
          <div class="form-actions">
            <button class="btn primary" id="scanLos">Auswertung starten</button>
          </div>
        </div>
      </div>
      <div id="scanStatus" style="margin-top:16px"></div>
    </div>

    <div class="panel">
      <div class="panel-head"><h2>Ergebnisse</h2>
        <p class="muted">${anzahl(profile.profile.length, 'Mitglied', 'Mitglieder')} ausgewertet.</p>
      </div>
      <div class="field" style="margin-bottom:14px">${auswahlFeld('pSuche', 'Name oder Einordnung suchen', 'frei',
        { filter: true, name: 'Ergebnisse durchsuchen' })}</div>
      <div id="pListe"></div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Frühere Läufe</h3></div>
      ${laeufe.laeufe.length ? laeufe.laeufe.map((l) => `
        <details class="info-row">
          <summary>${statusTag(l.status)}
            <span>${esc(SCAN_ZEITRAEUME[l.range_key] || l.range_key || '')}</span>
            <span class="muted rechts">${zeitpunkt(l.started_at)}</span></summary>
          <div class="why">
            ${anzahl(l.messages_seen, 'Nachricht', 'Nachrichten')}, ${anzahl(l.members_seen, 'Mitglied', 'Mitglieder')}.
            ${l.error ? `<br><strong>Fehler:</strong> ${esc(l.error)}` : ''}
            ${(l.summary && l.summary.uebersprungene_kanaele || []).length ?
              `<br>Übersprungen: ${l.summary.uebersprungene_kanaele.map((u) =>
                `#${esc(u.name || u.channel_id)} (${esc(u.grund)})`).join(', ')}` : ''}
          </div>
        </details>`).join('') : leer('Für diesen Server wurde noch nie eine Auswertung gemacht.', '🔬')}
    </div>`;

  $('#kAlle', ziel).addEventListener('click', () => $$('.cPick', ziel).forEach((c) => { c.checked = true; }));
  $('#kKeine', ziel).addEventListener('click', () => $$('.cPick', ziel).forEach((c) => { c.checked = false; }));

  const zeichneProfile = () => {
    const suche = $('#pSuche', ziel).value.trim().toLowerCase();
    const treffer = profile.profile.filter((p) => {
      if (!suche) return true;
      const tags = (p.tags || []).map((t) => t.label || t).join(' ');
      return `${p.stats?.name || ''} ${p.user_id} ${tags}`.toLowerCase().includes(suche);
    });
    $('#pListe', ziel).innerHTML = treffer.length ? treffer.slice(0, 300).map((p) => {
      const s = p.stats || {};
      return `<details class="info-row">
        <summary><strong>${s.name ? esc(s.name) : person(p.user_id, { fest: true })}</strong>
          ${(p.tags || []).map((t) => `<span class="tag accent">${esc(t.label || t)}</span>`).join('')}
          <span class="muted rechts">${num(s.nachrichten || 0)} Nachr.</span></summary>
        <div class="why">
          ${(p.tags || []).map((t) => `<div style="margin-bottom:6px"><strong>${esc(t.label || t)}:</strong>
            ${esc(t.grund || '')}</div>`).join('') || 'Keine Auffälligkeiten.'}
          <div style="margin-top:10px" class="mono">
            Ø ${s.laenge_schnitt || 0} Zeichen · Bilder ${s.bild_anteil || 0} % ·
            GIFs ${s.gif_anteil || 0} % · nachts ${s.nacht_anteil || 0} % ·
            Reaktionen ${s.reaktionen_pro_nachricht || 0}/Nachricht · Kanäle ${s.kanaele || 0}
          </div>
          ${p.ai_summary ? `<div class="notice" style="margin-top:10px">${esc(p.ai_summary)}</div>` : ''}
          <button class="btn sm" data-spieler data-person="${esc(p.user_id)}"
            style="margin-top:12px">Alles zu dieser Person</button>
        </div>
      </details>`;
    }).join('') : profile.profile.length ? leer('Niemand passt zu dieser Suche.', '🔍')
      : leer('Noch keine Auswertung vorhanden — starte oben eine.', '🔬');
    ladeNamenNach(treffer.slice(0, 300).filter((p) => !p.stats?.name).map((p) => p.user_id));
  };
  $('#pSuche', ziel).addEventListener('input', zeichneProfile);
  zeichneProfile();

  const scanFertig = () => zeichne('analyse', { leise: true });
  $('#scanLos', ziel).addEventListener('click', async () => {
    const kanalIds = $$('.cPick:checked', ziel).map((c) => c.value);
    const zeitraum = ($('input[name="zeitraum"]:checked', ziel) || {}).value || '3m';
    if (zeitraum === 'none') return toast('Zeitraum steht auf „gar nichts“ — es gibt nichts zu tun.', '');
    if (!kanalIds.length) return toast('Bitte mindestens einen Kanal auswählen.', 'bad');

    const ok = await bestaetige({
      titel: 'Auswertung starten?',
      gefahr: false,
      knopfText: 'Ja, starten',
      vorschau: `<div class="notice">
        <strong>${anzahl(kanalIds.length, 'Kanal', 'Kanäle')}</strong>, Zeitraum: <strong>${SCAN_ZEITRAEUME[zeitraum]}</strong>.<br><br>
        Der Bot liest die Nachrichten in kleinen Häppchen mit Pausen — er bleibt dabei normal
        bedienbar. Je nach Größe kann das einige Minuten bis Stunden dauern. Du kannst jederzeit
        abbrechen, und du musst die Seite nicht offen lassen.<br><br>
        <strong>Es werden keine Nachrichtentexte gespeichert.</strong></div>`,
    });
    if (!ok) return;

    try {
      const auftrag = await api('/api/scan/start', {
        json: { guild_id: gid, channel_ids: kanalIds, range_key: zeitraum, use_ai: $('#kiAn', ziel).checked },
      });
      if (auftrag.uebersprungen) return toast(auftrag.hinweis, '');
      toast('Auswertung gestartet.', 'ok');
      beobachteAuftrag(auftrag.id, $('#scanStatus', ziel), scanFertig);
    } catch (e) { fehler(e); }
  });

  const laufend = await api(`/api/jobs?guild_id=${gid}`).catch(() => null);
  const offen = laufend && laufend.laufend.find((j) => j.kind === 'scan.history');
  if (offen) beobachteAuftrag(offen.id, $('#scanStatus', ziel), scanFertig);
};

/* Einzelne Rollen, die der Bot trotz fertigem Auftrag nicht setzen konnte. */
function nichtGeklappt(job) {
  const r = (job.kind === 'role.apply' && job.result) || {};
  return [...(r.nicht_erlaubt || []), ...(r.fehlgeschlagen || [])];
}

function nichtGeklapptText(offen) {
  if (!offen.length) return '';
  const zeilen = offen.slice(0, 50).map((o) => `• ${esc(o.name || STATE.namen[o.user_id] || o.user_id)},
    Rolle ${rollenName(o.role_id)}: ${esc(o.grund)}`);
  if (offen.length > 50) zeilen.push(`… und ${offen.length - 50} weitere`);
  return `<br><strong>Nicht geklappt (${offen.length}):</strong><br>${zeilen.join('<br>')}`;
}

function meldeNichtGeklappt(offen) {
  toast(`Nicht alles hat geklappt (${offen.length}): ${offen[0].grund}`, 'bad');
}

/* Fortschritt eines Auftrags verfolgen, in einem Kasten der Seite.
   Es wird immer nur einer verfolgt. Kommt ein neuer dazu oder wurde der
   Kasten inzwischen neu gezeichnet, hört der alte von selbst auf. */
function beobachteAuftrag(id, box, danach = null) {
  const lauf = ++STATE.auftragLauf;
  let aussetzer = 0;
  let abbrechen = false;

  const tick = async () => {
    if (lauf !== STATE.auftragLauf || !box || !box.isConnected) return;
    let job;
    try {
      job = await api(`/api/jobs/${id}`);
      aussetzer = 0;
    } catch (e) {
      // Ein kurzer Aussetzer im Netz ist kein Grund aufzugeben - der Auftrag
      // läuft im Bot ja weiter.
      aussetzer += 1;
      if (aussetzer < 5) { setTimeout(tick, 5000); return; }
      box.innerHTML = `<div class="notice warn">Der Fortschritt lässt sich gerade nicht abrufen
        (${esc(e.message)}). Der Auftrag läuft im Bot weiter — lade die Seite später neu.</div>`;
      return;
    }
    if (lauf !== STATE.auftragLauf || !box.isConnected) return;

    const fertig = ['done', 'failed', 'cancelled'].includes(job.status);
    const offen = nichtGeklappt(job);
    box.innerHTML = `
      <div class="notice ${job.status === 'failed' ? 'bad' : offen.length ? 'warn' : job.status === 'done' ? 'ok' : ''}">
        <strong>${esc(job.kind_label)}</strong> — ${esc(zustandName(job.status))}
        ${job.stage ? `<br><span class="muted">${esc(job.stage)}</span>` : ''}
        ${job.total ? `<div class="progress" style="margin-top:10px">
          <i style="width:${job.percent || 0}%"></i></div>
          <span class="muted" style="font-size:.8rem">${num(job.progress)} von ${num(job.total)}</span>` : ''}
        ${job.error ? `<br>${esc(job.error)}` : ''}
        ${nichtGeklapptText(offen)}
        ${fertig ? '' : `<div style="margin-top:10px">
          <button class="btn sm danger" data-stopp ${abbrechen ? 'disabled' : ''}>${
            abbrechen ? 'Wird abgebrochen …' : 'Abbrechen'}</button></div>`}
      </div>`;
    const stopp = $('[data-stopp]', box);
    if (stopp) stopp.addEventListener('click', async () => {
      abbrechen = true;
      stopp.disabled = true;
      stopp.textContent = 'Wird abgebrochen …';
      try { await api(`/api/jobs/${id}/cancel`, { method: 'POST' }); }
      catch (e) { abbrechen = false; fehler(e); }
    });

    if (!fertig) { setTimeout(tick, 2500); return; }
    if (job.status === 'failed') {
      toast(`„${job.kind_label}“ fehlgeschlagen: ${job.error || 'ohne Angabe eines Grundes'}`, 'bad');
    } else if (offen.length) {
      meldeNichtGeklappt(offen);
    } else if (job.status === 'done') {
      toast(`${job.kind_label}: fertig.`, 'ok');
    }
    // Auch nach einem Abbruch: Der hinterlaesst oft ein Teilergebnis.
    if (danach && job.status !== 'failed') danach(job);
  };
  tick();
}

function zustandName(status) {
  return { pending: 'wartet', running: 'läuft', done: 'fertig',
           failed: 'fehlgeschlagen', cancelled: 'abgebrochen' }[status] || status;
}

/* --------------------------------------------------------------- Steuerung */
const BOTWERT_TEXT = {
  heartbeat_at: 'Letztes Lebenszeichen', started_at: 'Bot gestartet am',
  presence_status: 'Status in Discord', 'invite.max_member_age_days': 'Einladung zählt bis (Tage nach Beitritt)',
  migration_reset_buffs_2026_02_21: 'Umstellung: Verbesserungen zurückgesetzt',
  migration_remove_invalid_damage_buffs_2026_03_17: 'Umstellung: ungültige Verbesserungen entfernt',
};

RENDER.steuerung = async (ziel) => {
  const gid = STATE.guildId;
  // Die Kanalliste kommt von Discord, die Freigaben aus der Datenbank des Bots.
  const [d, kanalInfo] = await Promise.all([
    api('/api/guild-settings'),
    gid ? api(`/api/discord/${gid}/channels`).catch(() => null) : null,
  ]);
  const server = d.server || [];
  const kanaele = (kanalInfo && kanalInfo.kanaele) || [];
  merkeKanaele(kanaele);       // vor dem Zeichnen, sonst stehen dort Nummern
  const eigene = server.find((s) => String(s.guild_id) === String(gid));
  const frei = new Set((eigene ? eigene.erlaubte_kanaele : []).map(String));

  ziel.innerHTML = `
    ${gid ? `
    <div class="panel">
      <div class="panel-head"><h2>Kanal-Freigaben</h2>
        <p class="muted">Wo der Bot auf „${esc(serverName(gid))}“ auf Befehle antwortet. ${frei.size
          ? `Zurzeit <strong>${frei.size}</strong> ${frei.size === 1 ? 'Kanal' : 'Kanäle'} freigegeben —
             überall sonst bleibt er still.`
          : '<strong>Zurzeit ist kein Kanal freigegeben</strong>, der Bot antwortet auf diesem Server nirgends. '
            + 'Gib mindestens einen Kanal frei, damit er Befehle annimmt.'}</p></div>
      ${kanaele.length ? `
        <div class="pick-list rollbar" id="kanalListe" style="max-height:320px">
          ${kanaele.map((c) => `
            <label class="pick">
              <input type="checkbox" class="kPick" value="${esc(c.id)}"
                     ${frei.has(String(c.id)) ? 'checked' : ''}>
              <span class="pick-main"><strong class="pick-name">#${esc(c.name)}</strong>
                ${c.kategorie ? `<span class="pick-sub">${esc(c.kategorie)}</span>` : ''}</span>
            </label>`).join('')}
        </div>`
        : leer('Keine Kanäle gefunden. Ist der Bot-Token hinterlegt?')}
    </div>` : ''}

    <div class="panel">
      <div class="panel-head"><h2>Schalter je Server</h2>
        <p class="muted">Wirken sofort — genau wie im Entwicklerpanel des Bots.</p></div>
      ${server.length ? server.map((s) => `
        <details class="info-row" open data-merke="s${esc(s.guild_id)}">
          <summary><strong title="${esc(s.guild_id)}">${esc(serverName(s.guild_id))}</strong>
            ${s.wartungsmodus ? '<span class="tag warn">Wartung</span>' : ''}
            ${s.alpha ? '<span class="tag accent">Alpha</span>' : ''}
            ${s.beta ? '<span class="tag accent">Beta</span>' : ''}</summary>
          <div class="why">
            <div class="umschalter" style="margin-top:6px">
              ${schalter(s.guild_id, 'maintenance_mode', 'Wartungsmodus', s.wartungsmodus)}
              ${schalter(s.guild_id, 'alpha_enabled', 'Alpha-Phase', s.alpha)}
              ${schalter(s.guild_id, 'beta_enabled', 'Beta-Phase', s.beta)}
            </div>
            <p style="margin-top:10px">Freigegebene Kanäle: ${s.erlaubte_kanaele.length
              ? s.erlaubte_kanaele.map((c) => `<span class="tag">#${esc(kanalName(c))}</span>`).join(' ')
              : '<em>keine — der Bot antwortet dort nirgends</em>'}</p>
          </div>
        </details>`).join('') : leer('Für keinen Server sind bisher Einstellungen gespeichert.')}
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Interne Werte des Bots</h3>
        <p class="muted">Zur Kontrolle — hier wird nichts verändert.</p></div>
      ${Object.entries(d.bot || {}).map(([k, v]) => `<div class="bar-row">
        <span class="name" title="${esc(k)}">${esc(BOTWERT_TEXT[k] || k)}</span>
        <span class="val" title="${esc(v)}">${/_at$/.test(k) && Number(v) ? zeitpunkt(Number(v)) : esc(v)}</span></div>`).join('')
        || leer('Der Bot hat noch nichts abgelegt.')}
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Datenbank</h3>
        <p class="muted">Kopie ziehen, bevor du etwas Größeres vorhast.</p></div>
      <div id="dbZustand"><div class="skeleton" style="width:45%"></div></div>
      <div class="form-actions" style="margin-top:12px">
        <a class="btn" href="/api/datenbank/sicherung" download>Kopie herunterladen</a>
        <a class="btn ghost" href="/api/bericht.csv?bereich=spieler" download>Spieler als CSV</a>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Papierkorb</h3>
        <p class="muted">Gelöschtes bleibt hier liegen und lässt sich zurückholen.</p></div>
      <div id="papierkorbListe"><div class="skeleton"></div></div>
    </div>`;

  // Zustand der Datenbank
  api('/api/datenbank/pruefen').then((p) => {
    $('#dbZustand', ziel).innerHTML = `
      <div class="notice ${p.in_ordnung ? 'ok' : 'bad'}">
        ${p.in_ordnung
          ? `Die Datenbank ist in Ordnung — ${p.tabellen} Tabellen, ${bytes(p.groesse)}.`
          : `Die Prüfung meldet: <strong>${esc(p.ergebnis)}</strong>
             ${p.verwaiste_verweise ? `<br>${p.verwaiste_verweise} verwaiste Verweise.` : ''}`}
      </div>`;
  }).catch((e) => { $('#dbZustand', ziel).innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; });

  // Papierkorb
  const ladePapierkorb = async () => {
    const box = $('#papierkorbListe', ziel);
    try {
      const d = await api('/api/papierkorb');
      box.innerHTML = d.eintraege.length ? d.eintraege.map((e) => `
        ${zeile(`<strong>${esc(e.titel)}</strong>
          <span class="muted">· ${anzahl(e.anzahl, 'Eintrag', 'Einträge')}
          ${e.actor ? `· durch ${esc(e.actor)}` : ''} · ${zeitpunkt(e.erstellt_am)}</span>
          ${e.zurueckgeholt_am ? '<span class="tag ok">zurückgeholt</span>' : ''}`,
          `${e.zurueckgeholt_am ? '' : `<button class="btn sm" data-zurueck="${e.id}">Zurückholen</button>`}
           <button class="btn sm danger" data-weg="${e.id}">Endgültig löschen</button>`)}`).join('')
        : leer(`Nichts im Papierkorb. Gelöschtes bleibt ${d.aufbewahrung_tage} Tage liegen.`);

      $$('[data-zurueck]', box).forEach((b) => b.addEventListener('click', async () => {
        try {
          const r = await api(`/api/papierkorb/${b.dataset.zurueck}/zurueckholen`, { method: 'POST' });
          toast(`${r.gesamt} ${r.gesamt === 1 ? 'Eintrag' : 'Einträge'} zurückgeholt.`, 'ok');
          if (r.fehler && r.fehler.length) toast(`Teilweise fehlgeschlagen: ${r.fehler[0]}`, 'bad');
          ladePapierkorb();
        } catch (e) { fehler(e); }
      }));

      $$('[data-weg]', box).forEach((b) => b.addEventListener('click', async () => {
        const ok = await bestaetige({
          titel: 'Endgültig löschen?',
          warnung: 'Danach ist es wirklich weg — es gibt keinen zweiten Papierkorb.',
          knopfText: 'Ja, endgültig löschen',
        });
        if (!ok) return;
        try {
          await api(`/api/papierkorb/${b.dataset.weg}`, { method: 'DELETE' });
          toast('Endgültig gelöscht.', '');
          ladePapierkorb();
        } catch (e) { fehler(e); }
      }));
    } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };
  ladePapierkorb();

  // Ein Häkchen gibt einen Kanal frei oder sperrt ihn wieder.
  $$('.kPick', ziel).forEach((box) => box.addEventListener('change', async () => {
    const name = box.closest('.pick').querySelector('strong').textContent;
    const vorher = !box.checked;
    if (vorher && !$$('.kPick:checked', ziel).length) {
      // Das Häkchen bleibt bis zur Antwort stehen, denn der Dialog lässt sich
      // auch mit Escape schließen.
      box.checked = true;
      const ok = await bestaetige({
        titel: 'Letzten Kanal sperren?',
        warnung: 'Danach ist kein Kanal dieser Liste mehr freigegeben. '
          + 'Der Bot antwortet dann nirgends mehr, auch nicht auf Befehle.',
        vorschau: `<p>Gesperrt wird <strong>${esc(name)}</strong>. Du kannst jederzeit wieder einen Kanal freigeben.</p>`,
        knopfText: 'Ja, sperren',
      });
      if (!ok) return;
      box.checked = false;
    }
    try {
      await api('/api/actions/channel',
                { json: { guild_id: gid, channel_id: box.value, allow: box.checked } });
      toast(`${name} ${box.checked ? 'freigegeben' : 'gesperrt'}.`, 'ok', {
        label: 'Rückgängig',
        run: async () => {
          try {
            await api('/api/actions/channel',
                      { json: { guild_id: gid, channel_id: box.value, allow: vorher } });
            zeichne('steuerung', { leise: true });
          } catch (e) { fehler(e); }
        },
      });
      // Der einleitende Satz haengt an der Anzahl - also neu zeichnen.
      zeichne('steuerung', { leise: true });
    } catch (e) {
      box.checked = vorher;      // die Anzeige darf nicht luegen
      fehler(e);
    }
  }));

  $$('[data-flag]', ziel).forEach((b) => b.addEventListener('click', async () => {
    const { guild, flag, wert } = b.dataset;
    const neu = wert !== '1';
    const name = b.textContent.split(':')[0].trim();
    try {
      await api('/api/actions/flag', { json: { guild_id: guild, flag, enabled: neu } });
      toast(`${name} ist jetzt ${neu ? 'an' : 'aus'}.`, 'ok', {
        label: 'Rückgängig',
        run: async () => {
          try {
            await api('/api/actions/flag', { json: { guild_id: guild, flag, enabled: !neu } });
            zeichne('steuerung', { leise: true });
          } catch (e) { fehler(e); }
        },
      });
      zeichne('steuerung', { leise: true });
    } catch (e) { fehler(e); }
  }));

};

function schalter(guild, flag, label, aktiv) {
  return `<button class="btn sm ${aktiv ? 'primary' : 'ghost'}" data-flag="${esc(flag)}"
    data-guild="${esc(guild)}" data-wert="${aktiv ? '1' : '0'}" aria-pressed="${Boolean(aktiv)}"
    >${esc(label)}: ${aktiv ? 'an' : 'aus'}</button>`;
}

/* ------------------------------------------------------------- Live-Betrieb */
const OFFENE_SITZUNG = ['active', 'running', 'pending'];
const FERTIGER_THREAD = ['closed', 'archived', 'done', 'finished', 'deleted'];

RENDER.betrieb = async (ziel) => {
  const d = await api('/api/betrieb');
  merkeNamen(d.namen);
  const w = STATE.betrieb;
  const darfDiscord = Boolean(STATE.auth && STATE.auth.may_critical);
  const offeneSitzung = (x) => OFFENE_SITZUNG.includes(x.status);
  const offenerThread = (x) => !FERTIGER_THREAD.includes(x.status);
  const sitzungen = d.sitzungen.filter((x) => w.sitzungen === 'alle' || offeneSitzung(x));
  const threads = d.threads.filter((x) => w.threads === 'alle' || offenerThread(x));
  const wann = (z) => `<span class="muted">${vorWieLange(z)}</span>`;
  const anfragen = [
    ...d.kampfanfragen.map((a) => ({ am: a.created_at, text: `<span class="tag">Kampf</span>
      ${person(a.challenger_id)} fordert ${person(a.challenged_id)} heraus${
      a.challenger_card ? ` <span class="muted">mit ${esc(a.challenger_card)}</span>` : ''}` })),
    ...d.einladungen.map((a) => ({ am: a.created_at, text: `<span class="tag">Einladung</span>
      ${person(a.inviter_id)} hat ${person(a.invitee_id)} eingeladen` })),
  ].sort((a, b) => b.am - a.am);
  const aufraeumen = [['sitzungen', 'Sitzungen', 'Sitzung'], ['threads', 'Threads', 'Thread'], ['timer', 'Timer', 'Timer']];

  ziel.innerHTML = `
    <div class="grid cols-4">
      ${stat('Offene Sitzungen', num(d.zahlen.sitzungen_offen), 'Kämpfe und Missionen')}
      ${stat('Offene Threads', num(d.zahlen.threads_offen), 'vom Bot in Discord angelegt')}
      ${stat('Laufende Timer', num(d.zahlen.timer), 'warten auf einen Zug')}
      ${stat('Handelsposten', num(d.zahlen.handelsposten), 'offene Angebote')}
    </div>

    <div class="panel">
      <div class="panel-head"><h2>Sitzungen</h2>
        <p class="muted">Jeder Kampf und jede Mission, an die sich der Bot erinnert.</p>
        <div class="spacer"></div>
        ${umschalter('sitzungen', w.sitzungen, [['offen', 'Offen', d.zahlen.sitzungen_offen], ['alle', 'Alle']])}</div>
      <div class="rollbar" id="bSitzungen">
        ${sitzungen.map((x) => zeile(`<strong>${esc(artText(x.kind))}</strong> ${statusTag(x.status)}
          <span class="muted">Nr. ${esc(x.session_id)} · ${esc(serverName(x.guild_id))}</span>`,
          `${wann(x.updated_at)}${offeneSitzung(x)
            ? `<button class="btn sm" data-beenden="${esc(x.session_id)}">Beenden</button>` : ''}`)).join('')
          || leer(w.sitzungen === 'alle' ? 'Der Bot hat noch keine Sitzung gespeichert.'
            : 'Gerade läuft kein Kampf und keine Mission.', '😴')}
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h2>Threads</h2>
        <p class="muted">${darfDiscord ? 'Abhaken ändert nur diese Liste. Löschen entfernt den Thread auch in Discord.'
          : 'Abhaken ändert nur diese Liste. In Discord löschen geht nur aus dem Heimnetz.'}</p>
        <div class="spacer"></div>
        ${umschalter('threads', w.threads, [['offen', 'Offen', d.zahlen.threads_offen], ['alle', 'Alle']])}</div>
      <div class="rollbar" id="bThreads">
        ${threads.map((x) => zeile(`<strong>${esc(artText(x.kind))}</strong> ${statusTag(x.status)}
          <span class="muted">${esc(serverName(x.guild_id))}</span>
          ${x.status === 'deleted' ? '' : `<a class="link" target="_blank" rel="noopener"
            href="https://discord.com/channels/${esc(x.guild_id)}/${esc(x.thread_id)}">In Discord öffnen</a>`}`,
          `${wann(x.updated_at)}${offenerThread(x) ? `
            <button class="btn sm" data-abhaken="${esc(x.thread_id)}">Abhaken</button>
            ${darfDiscord ? `<button class="btn sm danger" data-thread="${esc(x.thread_id)}">Löschen</button>` : ''}` : ''}`)).join('')
          || leer(w.threads === 'alle' ? 'Der Bot hat noch keinen Thread angelegt.' : 'Kein Thread ist offen.', '🧵')}
      </div>
    </div>

    <div class="grid cols-2">
      <div class="panel">
        <div class="panel-head"><h3>Wartet auf Antwort</h3>
          <p class="muted">Herausforderungen und Einladungen, auf die noch niemand reagiert hat.</p></div>
        <div class="rollbar" id="bAnfragen">${anfragen.map((a) => zeile(a.text, wann(a.am))).join('')
          || leer('Nichts wartet.', '✅')}</div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Timer</h3>
          <p class="muted">Wer zu lange nicht zieht, verliert den Kampf.</p></div>
        <div class="rollbar" id="bTimer">${d.timer.map((t) => zeile(
          `${person(t.active_player_id)} ist am Zug
           <span class="muted">${esc(artText(t.kind))}, Runde ${num(t.round_number)}</span>`,
          wann(t.last_action_at))).join('') || leer('Kein Timer läuft.', '⏱')}</div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h2>Handelsposten</h2>
        <p class="muted">Karten, die Spieler zum Kauf anbieten. Gelöschte Angebote liegen
          danach im Papierkorb.</p></div>
      ${d.handelsposten.length ? `
        <label class="field"><span>Suchen</span>
          <input id="bHandelSuche" placeholder="Karte, Name oder Code" value="${esc(w.handel)}"></label>
        <div class="rollbar" id="bHandel" style="margin-top:12px"></div>`
        : leer('Niemand bietet gerade etwas an.', '🏪')}
    </div>

    <div class="panel">
      <div class="panel-head"><h2>Aufräumen</h2>
        <p class="muted">Entfernt Beendetes und alles, was sich seit 24 Stunden nicht mehr gerührt hat.
          Das können auch pausierte Missionen sein: Spielt jemand weiter, trägt der Bot sie wieder ein.
          Alles liegt danach im Papierkorb (Bot-Steuerung) und lässt sich zurückholen.</p></div>
      <div class="umschalter">
        ${aufraeumen.map(([was, name, eins]) => `<button class="btn" data-aufraeumen="${was}"
          ${d.aufraeumbar[was] ? '' : 'disabled'}>${d.aufraeumbar[was]
            ? `${anzahl(d.aufraeumbar[was], eins, name)} aufräumen` : `${name}: nichts zu tun`}</button>`).join('')}
      </div>
    </div>`;

  const neu = () => zeichne('betrieb', { leise: true });
  ['sitzungen', 'threads'].forEach((art) => $$(`[data-${art}]`, ziel).forEach((b) =>
    b.addEventListener('click', () => { w[art] = b.dataset[art]; neu(); })));

  $$('[data-beenden]', ziel).forEach((b) => b.addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Sitzung beenden?',
      vorschau: `<p>Der Bot stellt Nr. ${esc(b.dataset.beenden)} nach seinem nächsten Neustart nicht
        mehr wieder her. Ein Kampf, der gerade in Discord läuft, geht dort bis zum Ende weiter.</p>`,
      knopfText: 'Ja, beenden',
    });
    if (!ok) return;
    try {
      await api('/api/betrieb/sitzung/beenden', { json: { session_id: b.dataset.beenden } });
      toast('Sitzung beendet.', 'ok');
    } catch (e) { fehler(e); }
    neu();
  }));

  $$('[data-abhaken]', ziel).forEach((b) => b.addEventListener('click', () => gesperrt(b, async () => {
    try {
      await api('/api/betrieb/thread/abhaken', { json: { thread_id: b.dataset.abhaken } });
      toast('Abgehakt. In Discord steht der Thread noch.', 'ok');
    } catch (e) { fehler(e); }
    neu();
  })));

  $$('[data-thread]', ziel).forEach((b) => b.addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Thread in Discord löschen?',
      warnung: 'Der Thread verschwindet mit allen Nachrichten. Das lässt sich nicht zurücknehmen.',
      knopfText: 'Ja, in Discord löschen',
    });
    if (!ok) return;
    try {
      const a = await api('/api/betrieb/thread/loeschen', { json: { thread_id: b.dataset.thread } });
      toast(a.schon_weg ? 'Den Thread gab es in Discord schon nicht mehr. Er ist jetzt abgehakt.'
        : 'Thread gelöscht.', 'ok');
    } catch (e) { fehler(e); }
    neu();
  }));

  $$('[data-aufraeumen]', ziel).forEach((b) => b.addEventListener('click', async () => {
    const was = b.dataset.aufraeumen;
    const name = Object.fromEntries(aufraeumen)[was];
    const ok = await bestaetige({
      titel: `${name} aufräumen?`,
      vorschau: `<p>${anzahl(d.aufraeumbar[was], 'Eintrag kommt', 'Einträge kommen')} in den Papierkorb.</p>`,
      knopfText: 'Ja, aufräumen',
      gefahr: false,
    });
    if (!ok) return;
    try {
      const a = await api('/api/betrieb/aufraeumen', { json: { was } });
      toast(`${anzahl(a.entfernt, 'Eintrag', 'Einträge')} aufgeräumt.`, 'ok', rueckgaengigAusPapierkorb(a, neu));
    } catch (e) { fehler(e); }
    neu();
  }));

  const zeichneHandel = () => {
    const box = $('#bHandel', ziel);
    if (!box) return;
    const suche = w.handel.trim().toLowerCase();
    const treffer = d.handelsposten.filter((h) => !suche
      || `${h.card_name} ${h.code} ${h.seller_id} ${STATE.namen[h.seller_id] || ''}`.toLowerCase().includes(suche));
    box.innerHTML = treffer.map((h) => zeile(`<strong>${esc(h.card_name)}</strong> für ${num(h.preis)}
      <span class="muted">von</span> ${person(h.seller_id)} <span class="muted mono">${esc(h.code)}</span>`,
      `${wann(h.timestamp)}<button class="btn sm danger" data-angebot="${esc(h.code)}">Löschen</button>`)).join('')
      || leer('Kein Angebot passt zu dieser Suche.', '🔍');
    ladeNamenNach(treffer.map((h) => h.seller_id));
    $$('[data-angebot]', box).forEach((b) => b.addEventListener('click', async () => {
      const angebot = d.handelsposten.find((h) => h.code === b.dataset.angebot);
      const ok = await bestaetige({
        titel: 'Angebot löschen?',
        vorschau: `<p><strong>${esc(angebot.card_name)}</strong> für ${num(angebot.preis)} von
          ${person(angebot.seller_id, { fest: true })} verschwindet aus dem Handelsposten.</p>`,
        knopfText: 'Ja, löschen',
      });
      if (!ok) return;
      try {
        const a = await api('/api/betrieb/handelsposten/loeschen', { json: { code: angebot.code } });
        toast('Angebot gelöscht.', 'ok', rueckgaengigAusPapierkorb(a, neu));
      } catch (e) { fehler(e); }
      neu();
    }));
  };
  const suchfeld = $('#bHandelSuche', ziel);
  if (suchfeld) suchfeld.addEventListener('input', () => { w.handel = suchfeld.value; zeichneHandel(); });
  zeichneHandel();
};

/* „Rückgängig" für alles, was im Papierkorb gelandet ist. */
function rueckgaengigAusPapierkorb(antwort, danach) {
  if (!antwort.papierkorb_id) return null;
  return {
    label: 'Rückgängig',
    run: async () => {
      try {
        await api(`/api/papierkorb/${antwort.papierkorb_id}/zurueckholen`, { method: 'POST' });
        toast('Zurückgeholt.', 'ok');
        danach();
      } catch (e) { fehler(e); }
    },
  };
}

/* -------------------------------------------------------------- Protokolle */
const LOG_STUFEN = {
  fehler: ['Fehler', ['ERROR', 'CRITICAL'], 'bad'],
  warnung: ['Warnungen', ['WARNING'], 'warn'],
  info: ['Hinweise', ['INFO', 'DEBUG'], ''],
};
const LOG_TEXT = { CRITICAL: 'Schwerer Fehler', ERROR: 'Fehler', WARNING: 'Warnung', INFO: 'Hinweis', DEBUG: 'Technik' };

RENDER.protokolle = async (ziel) => {
  const w = STATE.protokoll;
  const altes = (await api('/api/protokoll/dashboard?limit=100').catch(() => ({ eintraege: [] }))).eintraege;
  const arten = [['bot', 'Bot'], ['website', 'Website'], ['waehrung', 'Infinitydust']];
  if (altes.length) arten.push(['dashboard', 'Früheres Dashboard']);
  if (!arten.some(([a]) => a === w.art)) w.art = 'bot';

  // Beim stillen Auffrischen darf nichts zusammenzucken: erst laden, dann
  // alles auf einmal austauschen.
  const inhalt = await { bot: botProtokoll, website: websiteProtokoll, waehrung: dustProtokoll,
                         dashboard: () => altesProtokoll(altes) }[w.art]();
  ziel.innerHTML = `<div class="panel">
    <div style="margin-bottom:18px">${umschalter('art', w.art, arten)}</div>
    ${inhalt}</div>`;

  $$('[data-art]', ziel).forEach((b) => b.addEventListener('click', () => {
    w.art = b.dataset.art;
    w.anzahl = 200;
    zeichne('protokolle', { leise: true });
  }));
  $$('[data-stufe]', ziel).forEach((b) => b.addEventListener('click', () => {
    w.stufe = b.dataset.stufe;
    w.anzahl = 200;
    zeichne('protokolle', { leise: true });
  }));
  const mehr = $('#logMehr', ziel);
  if (mehr) mehr.addEventListener('click', () => { w.anzahl += 300; zeichne('protokolle', { leise: true }); });

  const suche = $('#logSuche', ziel);
  if (suche) {
    let warten = null;
    suche.addEventListener('input', () => {
      w.suche = suche.value;
      clearTimeout(warten);
      // Nur die Liste austauschen, sonst verlöre das Feld beim Tippen den Cursor.
      warten = setTimeout(async () => {
        try {
          const d = await ladeBotProtokoll();
          if (suche.isConnected && suche.value === w.suche) $('#logListe', ziel).innerHTML = logListe(d);
        } catch (e) { fehler(e); }
      }, 250);
    });
  }
};

function ladeBotProtokoll() {
  const w = STATE.protokoll;
  const stufen = (LOG_STUFEN[w.stufe] || ['', []])[1].join(',');
  return api(`/api/logs?limit=${w.anzahl}&level=${stufen}&search=${encodeURIComponent(w.suche.trim())}`);
}

async function botProtokoll() {
  const w = STATE.protokoll;
  const d = await ladeBotProtokoll();
  if (!d.verfuegbar) {
    return `<div class="notice warn"><strong>Die Protokolldatei des Bots ist hier nicht zu finden.</strong><br>
      Gesucht wurde unter <span class="mono">${esc(d.pfad)}</span>. Liegt sie woanders, muss der Pfad
      im Stack <span class="mono">kartenbot-web</span> stimmen.</div>`;
  }
  const summe = (stufen) => stufen.reduce((n, s) => n + (d.anzahl[s] || 0), 0);
  const alle = Object.values(d.anzahl).reduce((a, b) => a + b, 0);
  return `
    <div class="panel-head"><h2>Meldungen des Bots</h2>
      <p class="muted">Neueste zuerst. Die Datei ist ${bytes(d.groesse)} groß.</p></div>
    <div class="form-row" style="align-items:end">
      <label class="field"><span>Suchen</span>
        <input id="logSuche" value="${esc(w.suche)}" placeholder="Text aus der Meldung"></label>
      ${umschalter('stufe', w.stufe, [['', 'Alle', alle],
        ...Object.entries(LOG_STUFEN).map(([k, [name, stufen]]) => [k, name, summe(stufen)])])}
    </div>
    <div id="logListe" style="margin-top:14px">${logListe(d)}</div>`;
}

function logListe(d) {
  if (!d.zeilen.length) return leer('Keine Meldung passt dazu.', '🔍');
  const art = Object.fromEntries(Object.values(LOG_STUFEN).flatMap(([, stufen, farbe]) => stufen.map((s) => [s, farbe])));
  return d.zeilen.map((z) => {
    const kern = `<span class="log-zeit">${z.epoch ? new Date(z.epoch * 1000).toLocaleString('de-DE',
      { dateStyle: 'short', timeStyle: 'medium' }) : esc(z.zeit)}</span>
      <span><span class="tag ${art[z.stufe] || ''}">${esc(LOG_TEXT[z.stufe] || z.stufe)}</span></span>
      <span class="log-text">${esc(z.text)}</span>`;
    return z.verlauf
      ? `<details class="log-eintrag" data-merke="l${esc(z.zeit + z.text.slice(0, 40))}">
          <summary><span class="log-zeile">${kern}</span></summary>
          <div class="verlauf">${esc(z.verlauf)}</div></details>`
      : `<div class="log-eintrag log-zeile">${kern}</div>`;
  }).join('') + (d.treffer > d.zeilen.length
    ? `<div class="form-actions"><button class="btn" id="logMehr">Ältere anzeigen
        (noch ${num(d.treffer - d.zeilen.length)})</button></div>` : '');
}

/* Worauf sich ein Eintrag bezieht. Eine Nummer kann eine Person oder ein
   Kanal sein - das verrät nur die Aktion. */
function auditZiel(e) {
  if (!e.target) return '';
  if (!/^\d{15,}$/.test(e.target)) return esc(AUFRAEUM_TEXT[e.target] || e.target);
  if (e.action.startsWith('kanal.')) return `#${esc(kanalName(e.target))}`;
  return person(e.target);
}
const AUFRAEUM_TEXT = { sitzungen: 'Sitzungen', threads: 'Threads', timer: 'Timer' };

async function websiteProtokoll() {
  if (STATE.guildId && !Object.keys(STATE.kanaele).length) {
    await api(`/api/discord/${STATE.guildId}/channels`).then((k) => merkeKanaele(k.kanaele || [])).catch(() => {});
  }
  const w = STATE.protokoll;
  const d = await api(`/api/audit?limit=${Math.min(w.anzahl, 500)}`);
  return `
    <div class="panel-head"><h2>Protokoll der Website</h2>
      <p class="muted">Jede Aktion, die hier ausgelöst wurde.</p>
      <div class="spacer"></div>
      <a class="btn sm" href="/api/bericht.csv?bereich=protokoll" download>Als CSV herunterladen</a></div>
    ${d.eintraege.map((e) => zeile(`${e.ok ? '' : '<span class="tag bad">Fehler</span>'}
      <strong>${esc(aktionText(e.action))}</strong> ${auditZiel(e)}
      <span class="muted">${esc([e.detail, e.actor && `durch ${e.actor}`].filter(Boolean).join(' · '))}</span>`,
      `<span class="muted">${zeitpunkt(e.created_at)}</span>`)).join('')
      || leer('Noch keine Aktionen protokolliert.')}
    ${d.eintraege.length >= w.anzahl && w.anzahl < 500
      ? '<div class="form-actions"><button class="btn" id="logMehr">Ältere anzeigen</button></div>' : ''}`;
}

async function dustProtokoll() {
  const d = await api('/api/protokoll/waehrung?limit=200');
  return `
    <div class="panel-head"><h2>Infinitydust von Hand gebucht</h2>
      <p class="muted">Von dieser Website und von den Admins im Discord.</p></div>
    ${d.eintraege.map((b) => zeile(dustText(b, person(b.target_id)), `<span class="muted">${zeitpunkt(b.created_at)}</span>`)).join('')
      || leer('Noch hat niemand Infinitydust von Hand vergeben.')}`;
}

function altesProtokoll(eintraege) {
  return `
    <div class="panel-head"><h2>Aus dem früheren Dashboard</h2>
      <p class="muted">Was dort geklickt wurde. Neues kommt hier nicht mehr dazu.</p></div>
    ${eintraege.map((e) => zeile(`<strong>${esc(e.action)}</strong> ${/^\d{15,}$/.test(e.target || '')
      ? person(e.target) : esc(e.target || '')} <span class="muted">${esc([e.amount && num(e.amount), e.detail]
        .filter(Boolean).join(' · '))}</span>`,
      `<span class="muted">${zeitpunkt(e.created_at)}</span>`)).join('')}`;
}

/* ----------------------------------------------------------- Einstellungen */
/* Was die Zug-Mitschrift bisher gesammelt hat.
   Steht bewusst ueber dem Schalter: Wer ihn umlegt, soll vorher sehen, was
   da ist - gesammelt wird nie still. */
function mitschriftStand(m) {
  if (!m) return '';
  if (!m.zuege) {
    return `<div class="notice" style="margin-bottom:16px">Noch nichts aufgezeichnet.
      Solange der Schalter aus ist, wird auch nichts gesammelt.</div>`;
  }
  const arten = { fight_pvp: 'gegen Mitspieler', fight_bot: 'gegen den Bot', mission: 'Missionen' };
  return `
    <div class="notice ok" style="margin-bottom:16px">
      <strong>${num(m.zuege)} Züge aus ${num(m.kaempfe)} Kämpfen</strong> aufgezeichnet${
        m.seit ? `, seit ${esc(zeitpunkt(m.seit))}` : ''}.<br>
      Davon zum Lernen brauchbar: <strong>${num(m.verwertbar)}</strong> —
      nur Züge aus Kämpfen, die zu Ende gespielt wurden.
      ${m.vom_bot ? `<br>${num(m.vom_bot)} davon sind Züge des Bots selbst.` : ''}
      ${(m.nach_art || []).length ? `<br><span class="muted">${m.nach_art.map((a) =>
        `${esc(arten[a.kampf_art] || a.kampf_art || 'unbekannt')}: ${num(a.zuege)}`).join(' · ')}</span>` : ''}
    </div>`;
}

/* ------------------------------------------------------- Gegner-Versionen */
/* Anlegen, bearbeiten, kopieren, loeschen - und festlegen, welche gilt.
   "Standard" ist fest eingebaut: nicht aenderbar, nicht loeschbar. Es muss
   immer einen Weg zurueck zu "spielt wie immer" geben. */
async function zeichneVersionen(wurzel) {
  const box = $('#versionenListe', wurzel);
  if (!box) return;
  let d;
  try {
    d = await api('/api/gegner-versionen');
  } catch (e) {
    box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`;
    return;
  }
  // Nach dem Speichern bleibt aufgeklappt, woran gerade gearbeitet wurde.
  const offene = $$('details[open][data-version]', box).map((el) => el.dataset.version);
  const aktivFuerAlle = Number(d.aktiv['*'] || 0);
  const stoff = d.lernstoff || { zuege: 0, kaempfe: 0, mitgeschrieben: 0 };

  /* Was aus echten Kaempfen gelernt wurde - je Version. Steht nur da, wenn
     wirklich gelernt wurde; ein leerer Kasten waere nur Platzverbrauch. */
  const lernBlock = (v) => {
    const stand = v.lernstand || {};
    const gewichte = v.gewichte || {};
    const namen = {
      control: 'Betäuben und Sperren',
      defense: 'Schützen und Ausweichen',
      setup: 'Vorbereiten',
      dot: 'Schaden über Runden',
    };
    const gelernt = Object.keys(gewichte).length > 0;
    return `
      <div class="lern-block">
        <h4>Aus echten Kämpfen gelernt</h4>
        ${gelernt ? `
          <div class="lern-werte">
            ${Object.entries(namen).map(([k, text]) => {
              const werte = (stand.grundlage || {})[k] || {};
              const grund = werte.grundgewicht;
              const neu = gewichte[k];
              const anders = werte.gelernt && neu !== grund;
              return `<div class="bar-row">
                <span class="name">${text}</span>
                <span class="val ${anders ? 'accent' : 'muted'}">
                  ${werte.gelernt ? `${grund} → ${neu}` : 'zu wenig Material'}</span>
              </div>`;
            }).join('')}
          </div>
          <p class="hint" style="white-space:pre-line">${esc(stand.text || '')}</p>
          <p class="hint">Gelernt am ${zeitpunkt(stand.stand_am)}.
            Die Gewichte wirken im <strong>Testlauf</strong> — der Kampf im Discord
            spielt unverändert weiter.</p>
          <div class="form-actions">
            <button class="btn sm" data-lernen="${v.id}">Neu lernen</button>
            <button class="btn danger sm" data-verlernen="${v.id}">Gelerntes verwerfen</button>
          </div>`
        : `
          <p class="hint">Noch nichts gelernt — diese Version rechnet mit den
            eingebauten Gewichten.</p>
          <p class="hint">Zur Verfügung stehen <strong>${num(stoff.zuege)}</strong>
            Entscheidungen aus <strong>${num(stoff.kaempfe)}</strong> gewonnenen
            Kämpfen${stoff.mitgeschrieben ? '' : ' — die Zug-Mitschrift ist noch aus'}.</p>
          <div class="form-actions">
            <button class="btn sm" data-lernen="${v.id}">Aus echten Kämpfen lernen</button>
          </div>`}
      </div>`;
  };

  box.innerHTML = `
    <label class="field" style="max-width:520px">
      <span>Welche Version gilt (für alle Server)</span>
      <select id="vAktiv">
        ${d.versionen.map((v) => `<option value="${v.id}" ${v.id === aktivFuerAlle ? 'selected' : ''}>
          ${esc(v.name)}${v.fehlerquote ? ` — Fehlerquote ${num(v.fehlerquote)}` : ''}</option>`).join('')}
      </select>
    </label>

    <div style="margin-top:18px">
      ${d.versionen.map((v) => `
        <details class="info-row" data-version="${v.id}" ${offene.includes(String(v.id)) ? 'open' : ''}>
          <summary><strong>${esc(v.name)}</strong>
            ${v.ist_standard ? '<span class="tag">fest eingebaut</span>' : ''}
            ${v.id === aktivFuerAlle ? '<span class="tag accent">gilt gerade</span>' : ''}
            <span class="muted rechts">Fehlerquote ${num(v.fehlerquote)}</span></summary>
          <div class="why">
            <p>${esc(v.beschreibung || 'Keine Beschreibung.')}</p>
            ${v.ist_standard ? `<p class="hint">Diese Version lässt sich nicht ändern.
              Wenn du etwas anderes willst, kopiere sie und ändere die Kopie.</p>
              <div class="form-actions"><button class="btn sm" data-kopieren="${v.id}">Kopieren</button></div>`
            : `<div class="form-row">
                <label class="field"><span>Name</span>
                  <input data-v="name" value="${esc(v.name)}"></label>
                <label class="field"><span>Fehlerquote (0 bis ${num(d.max_fehlerquote)})</span>
                  <input type="number" step="0.05" min="0" max="${d.max_fehlerquote}"
                         data-v="fehlerquote" value="${v.fehlerquote}"></label>
              </div>
              <label class="field" style="margin-top:10px"><span>Beschreibung</span>
                <textarea rows="2" data-v="beschreibung">${esc(v.beschreibung || '')}</textarea></label>
              <p class="hint" style="margin-top:6px">Die Beschreibung sieht man später im
                Discord bei der Auswahl — schreib hin, worauf man sich einlässt.</p>
              <div class="form-actions">
                <button class="btn primary sm" data-speichern="${v.id}">Speichern</button>
                <button class="btn sm" data-kopieren="${v.id}">Kopieren</button>
                <button class="btn danger sm" data-loeschen="${v.id}">Löschen</button>
              </div>
              ${lernBlock(v)}`}
          </div>
        </details>`).join('')}
    </div>

    <div class="form-row" style="margin-top:16px">
      <label class="field"><span>Neue Version anlegen</span>
        <input id="vNeuName" placeholder="z. B. Schwer"></label>
      <label class="field"><span>Fehlerquote</span>
        <input id="vNeuQuote" type="number" step="0.05" min="0" max="${d.max_fehlerquote}" value="0"></label>
    </div>
    <div class="form-actions">
      <button class="btn" id="vAnlegen">Anlegen</button>
    </div>
    <p class="hint">Fehlerquote 0 = der Bot spielt immer den besten Zug.
      0,3 = er greift in rund jedem dritten Zug absichtlich daneben.</p>`;

  const neuLaden = () => zeichneVersionen(wurzel);

  $('#vAktiv', box).addEventListener('change', async (e) => {
    try {
      await api('/api/gegner-versionen/aktiv', { json: { version_id: Number(e.target.value) } });
      toast('Gilt ab jetzt. Laufende Kämpfe behalten ihre Einstellung.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  });

  $('#vAnlegen', box).addEventListener('click', async () => {
    if (!$('#vNeuName', box).value.trim()) {
      $('#vNeuName', box).focus();
      return toast('Bitte gib der Version einen Namen.', 'bad');
    }
    try {
      await api('/api/gegner-versionen', { json: {
        name: $('#vNeuName', box).value,
        fehlerquote: Number($('#vNeuQuote', box).value) || 0,
      } });
      toast('Version angelegt.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  });

  $$('[data-speichern]', box).forEach((b) => b.addEventListener('click', async () => {
    const block = b.closest('[data-version]');
    try {
      await api(`/api/gegner-versionen/${b.dataset.speichern}`, {
        method: 'PUT',
        json: {
          name: $('[data-v="name"]', block).value,
          beschreibung: $('[data-v="beschreibung"]', block).value,
          fehlerquote: Number($('[data-v="fehlerquote"]', block).value) || 0,
        },
      });
      toast('Gespeichert.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  }));

  $$('[data-kopieren]', box).forEach((b) => b.addEventListener('click', async () => {
    const name = await frageText({ titel: 'Version kopieren', beschriftung: 'Wie soll die Kopie heißen?',
                                   knopfText: 'Kopieren' });
    if (!name) return;
    try {
      await api(`/api/gegner-versionen/${b.dataset.kopieren}/kopieren`, { json: { name } });
      toast('Kopiert.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  }));

  $$('[data-lernen]', box).forEach((b) => b.addEventListener('click', async () => {
    const vorher = b.textContent;
    b.disabled = true;
    b.textContent = 'Rechnet …';
    try {
      const v = await api(`/api/gegner-versionen/${b.dataset.lernen}/lernen`, { method: 'POST' });
      toast(`Gelernt aus ${num((v.lernstand || {}).zuege_verwertet || 0)} Entscheidungen.`, 'ok');
      neuLaden();
    } catch (err) {
      b.disabled = false;
      b.textContent = vorher;
      fehler(err);
    }
  }));

  $$('[data-verlernen]', box).forEach((b) => b.addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Das Gelernte verwerfen?',
      vorschau: '<p>Diese Version rechnet danach wieder mit den eingebauten Gewichten. '
        + 'Die mitgeschriebenen Züge bleiben erhalten — neu lernen geht jederzeit.</p>',
      knopfText: 'Ja, verwerfen',
    });
    if (!ok) return;
    try {
      await api(`/api/gegner-versionen/${b.dataset.verlernen}/lernen`, { method: 'DELETE' });
      toast('Verworfen.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  }));

  $$('[data-loeschen]', box).forEach((b) => b.addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Diese Version löschen?',
      vorschau: '<p>Wo sie gerade gilt, spielt der Bot danach wieder wie „Standard“.</p>',
      knopfText: 'Ja, löschen',
    });
    if (!ok) return;
    try {
      await api(`/api/gegner-versionen/${b.dataset.loeschen}`, { method: 'DELETE' });
      toast('Gelöscht.', 'ok');
      neuLaden();
    } catch (err) { fehler(err); }
  }));
}

RENDER.einstellungen = async (ziel) => {
  const [d, ki, modelle, test, mitschrift] = await Promise.all([
    api('/api/settings'),
    api('/api/ai/status').catch((e) => ({ ok: false, error: e.message })),
    // Nur fürs Auswahlfeld. Ist Ollama gerade weg, bleibt es eben ein Textfeld.
    api('/api/ai/models').then((m) => m.modelle).catch(() => null),
    api('/api/selbsttest').catch((e) => ({ pruefungen: [], fehler: e.message })),
    api('/api/mitschrift').catch(() => null),
  ]);
  const gruppen = {};
  d.einstellungen.forEach((e) => { (gruppen[e.group] = gruppen[e.group] || []).push(e); });

  ziel.innerHTML = `
    <div class="panel">
      <div class="panel-head"><h2>Selbsttest</h2>
        <p class="muted">Was funktioniert gerade, und was nicht.</p></div>
      ${(test.pruefungen || []).length ? `<div class="pruefliste">
        ${test.pruefungen.map((p) => `
          <div class="pruefzeile">
            <span class="pruef-zeichen ${p.ok ? 'ok' : 'bad'}">${p.ok ? '✓' : '✕'}</span>
            <span class="pruef-name">${esc(p.name)}</span>
            <span class="pruef-text ${p.ok ? 'muted' : ''}">${esc(p.text)}</span>
          </div>
          ${p.hinweis ? `<div class="pruef-hinweis">${esc(p.hinweis)}</div>` : ''}`).join('')}
      </div>` : `<div class="notice bad">Selbsttest nicht möglich: ${esc(test.fehler || '')}</div>`}
    </div>

    <div class="panel">
      <div class="panel-head"><h2>KI-Verbindung</h2></div>
      <div class="notice ${ki.ok ? 'ok' : 'warn'}">
        ${ki.ok ? `Ollama erreichbar unter <span class="mono">${esc(ki.url)}</span> (${esc(ki.version || '')}).
          Modell: <strong>${esc(ki.model || 'noch keines gewählt')}</strong>.`
        : `Ollama ist nicht erreichbar. ${esc(ki.error || '')}`}
      </div>
      <p class="muted" style="margin-top:12px">Zwei Modelle, zwei Aufgaben: Das eine
        wertet Texte aus, das andere liest eine Kampflage und leitet daraus eine
        Entscheidung ab. Jede Suche prüft genau ihre Aufgabe.</p>
      <div class="form-actions">
        <button class="btn" id="kiModelle">Modelle anzeigen</button>
        <button class="btn primary" id="kiFinden">Modell für die Auswertung suchen</button>
        <button class="btn primary" id="kiFindenKampf">Modell für den Testlauf suchen</button>
      </div>
      <div id="kiOut" style="margin-top:14px"></div>
    </div>

    ${Object.entries(gruppen).map(([gruppe, felder]) => `
      <div class="panel">
        <div class="panel-head"><h3>${esc(gruppe)}</h3></div>
        ${gruppe === 'Kämpfe' ? mitschriftStand(mitschrift) : ''}
        <div style="display:grid;gap:18px">
          ${felder.map((f) => feldHtml(f, modelle)).join('')}
        </div>
      </div>`).join('')}

    <div class="form-actions" id="setLeiste">
      <button class="btn primary" id="setSpeichern">Einstellungen speichern</button>
      <span class="muted" id="setHinweis"></span>
    </div>

    <div class="panel" id="versionenPanel">
      <div class="panel-head"><h3>Gegner-Versionen</h3>
        <p class="muted">Wie schwer soll der Bot sein? Eine Version ist ein benannter
          Satz Einstellungen. „Standard“ ist fest eingebaut und spielt so gut er kann.</p>
      </div>
      <div id="versionenListe"></div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Zugang zurücksetzen</h3></div>
      <p class="muted">Hebt die Bindung an dein Discord-Konto auf. Der nächste erfolgreiche
        Discord-Login beansprucht den Zugang dann neu. Nur aus dem Heimnetz möglich.</p>
      <div class="form-actions"><button class="btn danger" id="ownerReset">Besitzer zurücksetzen</button></div>
    </div>`;

  // Sagen, dass noch etwas offen ist - sonst geht man weg und es ist weg.
  const geaendert = () => { $('#setHinweis', ziel).textContent = 'Noch nicht gespeichert.'; };
  $$('[data-key]', ziel).forEach((el) => {
    el.addEventListener('input', geaendert);
    el.addEventListener('change', geaendert);
  });
  $('#setSpeichern', ziel).addEventListener('click', (e) => gesperrt(e.currentTarget, async () => {
    const changes = {};
    $$('[data-key]', ziel).forEach((el) => {
      changes[el.dataset.key] = el.type === 'checkbox' ? (el.checked ? '1' : '0') : el.value;
    });
    try {
      await api('/api/settings', { json: { changes } });
      toast('Gespeichert.', 'ok');
      $('#setHinweis', ziel).textContent = '';
      uebernimmAnzeige(changes);
    } catch (err) { fehler(err); }
  }));

  $('#kiModelle', ziel).addEventListener('click', async () => {
    const box = $('#kiOut', ziel);
    box.innerHTML = '<div class="skeleton"></div>';
    try {
      const m = await api('/api/ai/models');
      box.innerHTML = `<div class="table-wrap"><table>
        <thead><tr><th>Modell</th><th>Größe</th><th>Parameter</th></tr></thead><tbody>
        ${m.modelle.map((x) => `<tr><td class="mono">${esc(x.name)}</td>
          <td class="num">${bytes(x.size)}</td><td>${esc(x.parameter_size || '')}</td></tr>`).join('')}
      </tbody></table></div>`;
    } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  });

  /* Beide Finder arbeiten gleich - nur Aufgabe und Zieleinstellung sind andere. */
  const sucheModell = async (art) => {
    const kampf = art === 'kampf';
    const box = $('#kiOut', ziel);
    box.innerHTML = `<div class="notice">Mehrere Modelle werden gleichzeitig geprüft
      ${kampf ? '— jedes muss drei Kampflagen richtig einschätzen' : 'mit einer kleinen Testaufgabe'}.
      Das kann ein bis zwei Minuten dauern …</div><div class="skeleton"></div>`;
    try {
      const r = await api('/api/ai/find-model', { json: { timeout: 90, art } });
      const schluessel = kampf ? 'ollama.model_kampf' : 'ollama.model';
      box.innerHTML = `
        ${r.recommended ? `<div class="notice ok">Empfehlung für
          ${kampf ? 'den Testlauf' : 'die Auswertung'}: <strong>${esc(r.recommended)}</strong>
          — ${kampf ? 'trifft die Entscheidungen und ist dabei am schnellsten'
                    : 'schnellstes Modell, das die Testaufgabe richtig löst'}.
          <button class="btn sm" id="kiUebernehmen" style="margin-left:10px">Übernehmen</button></div>`
        : '<div class="notice warn">Kein Modell hat die Aufgabe bestanden.</div>'}
        <div class="table-wrap" style="margin-top:12px"><table>
          <thead><tr><th>Modell</th><th>Ergebnis</th><th class="num">Dauer</th><th>Antwort</th></tr></thead><tbody>
          ${r.tested.map((t) => `<tr><td class="mono">${esc(t.model)}</td>
            <td>${t.ok ? '<span class="tag ok">geeignet</span>' : '<span class="tag bad">ungeeignet</span>'}
              ${t.von ? `<span class="muted"> ${t.treffer}/${t.von}</span>` : ''}</td>
            <td class="num">${t.seconds ? `${t.seconds} s` : '—'}</td>
            <td class="muted">${esc((t.answer || t.error || '').slice(0, 70))}</td></tr>`).join('')}
        </tbody></table></div>`;
      const uebernehmen = $('#kiUebernehmen', box);
      if (uebernehmen) {
        uebernehmen.addEventListener('click', async () => {
          try {
            await api('/api/settings', { json: { changes: { [schluessel]: r.recommended } } });
            toast(`Modell „${r.recommended}“ übernommen.`, 'ok');
            zeichne('einstellungen');
          } catch (e) { fehler(e); }
        });
      }
    } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };
  // Beide schreiben in denselben Kasten - also immer nur eine Suche auf einmal.
  const finder = [$('#kiFinden', ziel), $('#kiFindenKampf', ziel)];
  finder.forEach((knopf, i) => knopf.addEventListener('click', async () => {
    finder.forEach((b) => { b.disabled = true; });
    await sucheModell(i ? 'kampf' : 'verstaendnis');
    finder.forEach((b) => { b.disabled = false; });
  }));

  zeichneVersionen(ziel);

  $('#ownerReset', ziel).addEventListener('click', async () => {
    const ok = await bestaetige({
      titel: 'Besitzer wirklich zurücksetzen?',
      warnung: 'Danach kann sich das nächste Discord-Konto, das sich anmeldet, als Besitzer eintragen. '
        + 'Mach das nur, wenn du das Konto wechseln willst.',
      vorschau: '<p>Die Passwort-Hürde bleibt unverändert bestehen.</p>',
      knopfText: 'Ja, zurücksetzen',
    });
    if (!ok) return;
    try { await api('/api/auth/owner/reset', { method: 'POST' }); toast('Zurückgesetzt.', 'ok'); }
    catch (e) { fehler(e); }
  });
};

function feldHtml(f, modelle) {
  const gemeinsam = `data-key="${esc(f.key)}"`;
  let eingabe;
  if (f.type === 'bool') {
    // Kästchen und Text gehören in eine Zeile, sonst hängt das Kästchen allein da.
    return `<label class="field schalter"><input type="checkbox" ${gemeinsam} ${f.value === '1' ? 'checked' : ''}>
      <span>${esc(f.label)}</span><span class="hint">${esc(f.help)}</span></label>`;
  }
  if (['ollama.model', 'ollama.model_kampf'].includes(f.key) && modelle && modelle.length) {
    // Auswahl statt Abtippen: die Namen kommen direkt von Ollama, damit hier
    // kein Modell landen kann, das gar nicht installiert ist.
    const bekannt = modelle.some((m) => m.name === f.value);
    eingabe = `<select ${gemeinsam}>
      <option value="">${f.key === 'ollama.model' ? '— keines (KI-Auswertung aus) —' : '— dasselbe wie für die Auswertung —'}</option>
      ${modelle.map((m) => `<option value="${esc(m.name)}" ${m.name === f.value ? 'selected' : ''}
        >${esc(m.name)}${m.parameter_size ? ` · ${esc(m.parameter_size)}` : ''}</option>`).join('')}
      ${f.value && !bekannt
        ? `<option value="${esc(f.value)}" selected>${esc(f.value)} (nicht installiert)</option>` : ''}
    </select>`;
  } else if (f.type === 'choice') {
    eingabe = `<select ${gemeinsam}>${f.choices.map((c) =>
      `<option value="${esc(c)}" ${c === f.value ? 'selected' : ''}>${esc((f.choice_labels || {})[c] || c)}</option>`).join('')}</select>`;
  } else if (f.type === 'textarea') {
    eingabe = `<textarea ${gemeinsam}>${esc(f.value)}</textarea>`;
  } else {
    eingabe = `<input type="${f.type === 'int' ? 'number' : 'text'}" ${gemeinsam} value="${esc(f.value)}">`;
  }
  return `<label class="field"><span>${esc(f.label)}</span>${eingabe}
    <span class="hint">${esc(f.help)}</span></label>`;
}

/* ------------------------------------------------------------ Globale Suche */
function baueSuchEintraege() {
  const eintraege = Object.entries(TABS).map(([key, t]) => ({
    titel: t.titel, unter: t.hinweis, icon: '›', run: () => gehZu(key),
  }));
  eintraege.push(
    { titel: 'Karte geben', unter: 'Spieler → Geben und nehmen', icon: '🃏', run: () => gehZu('spieler') },
    { titel: 'Infinitydust geben', unter: 'Spieler → Geben und nehmen', icon: '💎', run: () => gehZu('spieler') },
    { titel: 'Units geben', unter: 'Spieler → Geben und nehmen', icon: '🔷', run: () => gehZu('spieler') },
    { titel: 'Rolle vergeben', unter: 'Rollen & Mitglieder', icon: '🛡', run: () => gehZu('rollen') },
    { titel: 'Rechte einer Person prüfen', unter: 'Rollen & Mitglieder', icon: '🔎', run: () => gehZu('rollen') },
    { titel: 'Verlauf auswerten', unter: 'Server-Analyse', icon: '🔬', run: () => gehZu('analyse') },
    { titel: 'Papierkorb', unter: 'Bot-Steuerung', icon: '🗑', run: () => gehZu('steuerung') },
    { titel: 'Handelsposten', unter: 'Live-Betrieb', icon: '🏪', run: () => gehZu('betrieb') },
    { titel: 'Aufräumen', unter: 'Live-Betrieb', icon: '🧹', run: () => gehZu('betrieb') },
    { titel: 'Fehlermeldungen des Bots', unter: 'Protokolle', icon: '⚠', run: () => {
      STATE.protokoll = { ...STATE.protokoll, art: 'bot', stufe: 'fehler', suche: '' };
      gehZu('protokolle');
    } },
    { titel: 'Wartungsmodus umschalten', unter: 'Bot-Steuerung', icon: '🎛', run: () => gehZu('steuerung') },
    { titel: 'KI-Modell suchen', unter: 'Einstellungen → KI', icon: '🤖', run: () => gehZu('einstellungen') },
    { titel: 'Design wechseln', unter: 'Einstellungen → Darstellung', icon: '🌓', run: () => gehZu('einstellungen') },
  );
  return eintraege;
}

let _sucheAuswahl = 0;
let _sucheTreffer = [];
let _sucheLauf = 0;         // nur die Antwort auf die letzte Eingabe zählt

function oeffneSuche() {
  if (!$('#modal').hidden) return;      // hinter einem offenen Fenster stört sie nur
  schliesseMenue();
  $('#palette').hidden = false;
  sperreRollen();
  $('#paletteInput').value = '';
  sucheAktualisieren('');
  $('#paletteInput').focus();
}
function schliesseSuche() {
  _sucheLauf += 1;
  $('#palette').hidden = true;
  sperreRollen();
}

async function sucheAktualisieren(text) {
  const meine = ++_sucheLauf;
  const suche = text.trim().toLowerCase();
  const alle = baueSuchEintraege();
  const bereiche = suche
    ? alle.filter((e) => `${e.titel} ${e.unter}`.toLowerCase().includes(suche)) : alle;
  // Was im Titel vorkommt, ist eher gemeint als ein Treffer in der Erklärung.
  if (suche) {
    const imTitel = (e) => (e.titel.toLowerCase().includes(suche) ? 0 : 1);
    bereiche.sort((a, b) => imTitel(a) - imTitel(b));
  }

  // Ist die Eingabe eine Discord-ID? Dann direkt anbieten.
  if (/^\d{15,22}$/.test(suche)) {
    bereiche.unshift({ titel: `Spieler ${suche}`, unter: 'Alles zu dieser Person', icon: '👤',
                       run: () => oeffneSpieler(suche) });
  }
  _sucheTreffer = bereiche;
  _sucheAuswahl = 0;
  zeichneSuche(suche.length > 1);
  if (suche.length < 2) return;

  // Kurz warten, damit nicht jeder Buchstabe eine Anfrage auslöst.
  await new Promise((weiter) => { setTimeout(weiter, 180); });
  if (meine !== _sucheLauf) return;
  const [leute, karten] = await Promise.all([
    /^\d+$/.test(suche) ? [] : api(`/api/names/search?q=${encodeURIComponent(suche)}`)
      .then((d) => d.treffer).catch(() => []),
    ladeKarten().catch(() => []),
  ]);
  if (meine !== _sucheLauf) return;
  _sucheTreffer = [
    ...bereiche,
    ...leute.slice(0, 6).map((t) => ({ titel: t.name, unter: 'Spieler', icon: '👤',
      run: () => { STATE.namen[t.id] = STATE.namen[t.id] || t.name; oeffneSpieler(t.id); } })),
    ...karten.filter((k) => k.name.toLowerCase().includes(suche)).slice(0, 6).map((k) => ({
      titel: k.name, unter: `Karte · ${k.seltenheit || '?'}`, icon: '🃏',
      run: () => { STATE.kartenBereich = 'helden'; STATE.offeneKarte = k.name; STATE.kartenHoehe = 0; gehZu('karten'); } })),
  ];
  zeichneSuche();
}

function zeichneSuche(sucht = false) {
  const box = $('#paletteResults');
  box.innerHTML = _sucheTreffer.length ? _sucheTreffer.map((e, i) => `
    <div class="palette-item ${i === _sucheAuswahl ? 'sel' : ''}" data-i="${i}">
      <span aria-hidden="true">${e.icon}</span>
      <span class="pi-main"><span class="pi-title">${esc(e.titel)}</span>
        <span class="pi-sub">${esc(e.unter)}</span></span></div>`).join('')
    : `<p class="muted" style="padding:16px">${sucht ? 'Sucht …' : 'Nichts gefunden.'}</p>`;
  $$('.palette-item', box).forEach((el) => el.addEventListener('click', () => {
    schliesseSuche();
    _sucheTreffer[Number(el.dataset.i)].run();
  }));
  // Mit den Pfeiltasten über den Rand hinaus: die Liste rollt mit.
  const gewaehlt = $('.palette-item.sel', box);
  if (gewaehlt) gewaehlt.scrollIntoView({ block: 'nearest' });
}

/* ---------------------------------------------------------------- Design */
function wendeDesignAn(theme) {
  const wert = theme || localStorage.getItem('kbweb.theme') || 'dark';
  localStorage.setItem('kbweb.theme', wert);
  const hell = wert === 'auto'
    ? window.matchMedia('(prefers-color-scheme: light)').matches : wert === 'light';
  document.documentElement.dataset.theme = hell ? 'light' : 'dark';
  // Die Leiste über der Seite auf dem Handy soll dieselbe Farbe haben.
  $('meta[name="theme-color"]').content = hell ? '#f5f7fc' : '#0a0e17';
}

/* Einstellungen, die diese Oberfläche selbst betreffen. */
function uebernimmAnzeige(werte) {
  STATE.undoSekunden = parseInt(werte['ui.confirm_seconds'], 10) || 10;
  wendeDesignAn(werte['ui.theme']);
}

/* ----------------------------------------------------------------- Start */
async function ladeServer() {
  try {
    const d = await api('/api/discord/guilds');
    STATE.guilds = d.server || [];
  } catch (_) {
    STATE.guilds = [];
  }
  const sel = $('#guildSelect');
  if (!STATE.guilds.length) {
    sel.innerHTML = '<option value="">kein Server erreichbar</option>';
    return;
  }
  sel.innerHTML = STATE.guilds.map((g) =>
    `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join('');
  if (!STATE.guildId || !STATE.guilds.some((g) => g.id === STATE.guildId)) {
    STATE.guildId = STATE.guilds[0].id;
  }
  sel.value = STATE.guildId;
  localStorage.setItem('kbweb.guild', STATE.guildId);
  waermeNamenAuf();
}

async function aktualisiereKopf() {
  try {
    const d = await api('/api/overview');
    const pill = $('#botState');
    pill.className = `pill ${d.online ? 'online' : 'offline'}`;
    pill.lastElementChild.textContent = d.online ? 'Bot läuft' : 'Bot offline';
  } catch (_) { /* Kopfzeile ist Beiwerk — Fehler hier nicht melden */ }
  if (STATE.auth) {
    $('#tierState').title = STATE.auth.may_critical
      ? 'Du bist im Heimnetz. Alles ist erlaubt.'
      : 'Von unterwegs sind Eingriffe in Discord gesperrt. Im Heimnetz geht alles.';
    $('#tierState').textContent = STATE.auth.tier_label +
      (STATE.auth.may_critical ? '' : ' · eingeschränkt');
  }
}

async function starte() {
  $('#gate').hidden = true;
  $('#app').hidden = false;
  zeigeVersion();
  STATE.auth = await api('/api/auth/status');
  await Promise.all([
    ladeServer(),
    // Was in den Einstellungen steht, gilt ab dem ersten Bild - auch auf einem
    // Gerät, auf dem noch nie gespeichert wurde.
    api('/api/settings').then((d) => uebernimmAnzeige(Object.fromEntries(
      d.einstellungen.map((e) => [e.key, e.value])))).catch(() => {}),
  ]);
  aktualisiereKopf();
  pruefeUpdate();
  const ausHash = (location.hash.match(/^#\/(\w+)/) || [])[1];
  gehZu(ausHash && TABS[ausHash] ? ausHash : 'uebersicht');
  // Nach einer erneuten Anmeldung laufen die Uhren schon.
  if (!_uhren) {
    _uhren = [setInterval(aktualisiereKopf, 30000), setInterval(frischeAuf, 30000)];
  }
}
let _uhren = null;

/* Gibt es auf GitHub eine neuere Version? Das Backend fragt nach, nicht der
   Browser - und nur alle paar Stunden. */
async function pruefeUpdate() {
  try {
    const d = await api('/api/update-check');
    const feld = $('#updateState');
    feld.hidden = !d.neu;
    if (!d.neu) return;
    feld.textContent = `Version ${d.neueste} ist da`;
    feld.title = 'In Portainer: kartenbot-web → Update the stack. '
      + 'Danach web/static als ZIP in WebHafen hochladen.';
  } catch { /* Ein Update-Hinweis ist Beiwerk. */ }
}

/* Ist a aelter als b? Zahlenweise, damit 1.10 nicht vor 1.9 landet. */
function versionKleiner(a, b) {
  const teile = (v) => String(v).split('.').map((n) => Number(n) || 0);
  const [x, y] = [teile(a), teile(b)];
  for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
    if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0);
  }
  return false;
}

async function zeigeVersion() {
  // Die Backend-Version kommt per API, die der Oberflaeche steckt oben in
  // dieser Datei. Weichen sie ab, wurde nur eines der drei Teile
  // aktualisiert - und genau dieser Fall sieht aus wie ein Programmfehler,
  // ist aber keiner: Knoepfe fehlen, Bereiche sind nicht da, und man sucht
  // den Fehler im Code statt beim Hochladen.
  const feld = $('#versionLabel');
  if (!feld) return;
  try {
    const info = await api('/api/health');
    const backend = (info && info.version) || '';
    if (!backend) return;
    if (backend === OBERFLAECHE_VERSION) {
      feld.textContent = `Web v${backend}`;
      return;
    }
    feld.textContent = `Oberfläche v${OBERFLAECHE_VERSION} · Backend v${backend}`;
    feld.classList.add('version-ungleich');
    $$('.version-warnung').forEach((el) => el.remove());
    const balken = document.createElement('div');
    balken.className = 'version-warnung';
    balken.innerHTML = `<strong>Die drei Teile passen nicht zusammen.</strong>
      Die Oberfläche ist <strong>v${esc(OBERFLAECHE_VERSION)}</strong>, das Backend
      <strong>v${esc(backend)}</strong>. Dadurch fehlen Knöpfe und ganze Bereiche —
      das ist kein Fehler im Programm.<br>
      ${versionKleiner(OBERFLAECHE_VERSION, backend)
        ? 'Lade <code>web/static</code> als ZIP in WebHafen hoch (Ordner vorher leeren) und drücke Strg+F5.'
        : 'Aktualisiere den Stack in Portainer (kartenbot-web → Update the stack).'}`;
    document.body.prepend(balken);
  } catch {
    /* Ohne Verbindung bleibt schlicht "Web" stehen - kein Grund fuer Laerm. */
  }
}

function bindeGlobales() {
  $$('.nav-item').forEach((b) => b.addEventListener('click', () => gehZu(b.dataset.tab)));
  $('#refresh').addEventListener('click', () => {
    _kartenCache = null;
    _schurkenCache = null;
    zeichne(STATE.tab, { leise: true });
  });
  $('#menuOpen').addEventListener('click', () => {
    $('#sidebar').classList.add('open');
    sperreRollen();
  });
  $('#menuClose').addEventListener('click', schliesseMenue);
  $('#sidebarBack').addEventListener('click', schliesseMenue);
  // Namen sind überall anklickbar - auch die, die erst später gezeichnet werden.
  document.addEventListener('click', (e) => {
    const wer = e.target.closest('[data-spieler]');
    if (wer) oeffneSpieler(wer.dataset.person);
  });
  // Danebentippen schließt eine offene Vorschlagsliste.
  document.addEventListener('pointerdown', (e) => {
    $$('.pfeld-liste:not([hidden])').forEach((liste) => {
      const feld = liste.closest('.pfeld');
      if (feld.contains(e.target)) return;
      liste.hidden = true;
      $('.pfeld-eingabe', feld).setAttribute('aria-expanded', 'false');
    });
  });
  // Ein Bild, das nicht lädt, hinterlässt sonst ein kaputtes Symbol. Dann
  // lieber dasselbe Zeichen wie bei Karten ganz ohne Bild. Der Fehler steigt
  // nicht auf, deshalb wird er schon auf dem Hinweg abgefangen.
  document.addEventListener('error', (e) => {
    const bild = e.target;
    if (!(bild instanceof HTMLImageElement)) return;
    // Die Vorschaubilder nur ausblenden: In demselben Bild steht gleich
    // vielleicht eine andere Adresse, etwa beim Tippen oder beim Umschalten.
    if (bild.matches('.design-mini, .dv-bild')) { bild.hidden = true; return; }
    const ersatz = document.createElement('div');
    ersatz.className = bild.closest('.kachel') ? 'kachel-ohne-bild' : 'karte-bild karte-ohne-bild';
    ersatz.textContent = '🃏';
    bild.replaceWith(ersatz);
  }, true);
  window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => wendeDesignAn());
  $('#searchTrigger').addEventListener('click', oeffneSuche);
  $('#guildSelect').addEventListener('change', (e) => {
    STATE.guildId = e.target.value;
    localStorage.setItem('kbweb.guild', STATE.guildId);
    zeichne(STATE.tab);
  });

  $$('[data-close]').forEach((el) => el.addEventListener('click', () => {
    if (el.closest('#modal')) schliesseDialog(); else schliesseSuche();
  }));

  $('#paletteInput').addEventListener('input', (e) => sucheAktualisieren(e.target.value));

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      $('#palette').hidden ? oeffneSuche() : schliesseSuche();
      return;
    }
    if (e.key === 'Escape') {
      // Immer nur das Oberste schließen.
      if (!$('#modal').hidden) schliesseDialog();
      else if (!$('#palette').hidden) schliesseSuche();
      else schliesseMenue();
      return;
    }
    if (e.key === 'Tab') {
      if (!$('#modal').hidden) halteFokus(e, $('.modal-box'));
      else if (!$('#palette').hidden) halteFokus(e, $('.palette-box'));
      return;
    }
    if ($('#palette').hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const richtung = e.key === 'ArrowDown' ? 1 : -1;
      _sucheAuswahl = (_sucheAuswahl + richtung + _sucheTreffer.length) % Math.max(_sucheTreffer.length, 1);
      zeichneSuche();
    } else if (e.key === 'Enter' && _sucheTreffer[_sucheAuswahl]) {
      e.preventDefault();
      schliesseSuche();
      _sucheTreffer[_sucheAuswahl].run();
    }
  });

  window.addEventListener('hashchange', () => {
    const tab = (location.hash.match(/^#\/(\w+)/) || [])[1];
    if (tab && TABS[tab] && tab !== STATE.tab) gehZu(tab);
  });
}

(async function haupt() {
  wendeDesignAn();
  bindeAnmeldung();
  bindeGlobales();
  try {
    if (await pruefeAnmeldung()) await starte();
  } catch (e) {
    zeigeAnmeldung();
    $('#gateError').hidden = false;
    $('#gateError').textContent = e.message;
  }
})();
