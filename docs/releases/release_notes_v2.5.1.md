# 📄 Update v2.5.1 — Große Durchsicht

Kein neues Feature, dafür wurde der ganze Bot durchgesehen. Kämpfe laufen schneller,
Fähigkeiten tun endlich überall, was auf der Karte steht, und viele kleine Ärgernisse sind weg.

## ⚡ Schneller
- **Züge fühlen sich deutlich flotter an.** Der Bot wartet nicht mehr darauf, dass Discord das
  Kampf-Log geändert hat. Gemessen (mit 150 ms je Discord-Aufruf): gegen Spieler 0,4 statt
  1,0 Sekunden, gegen den Bot 0,5 statt 1,0 Sekunden.

## ⚔️ Kämpfe
- **Fähigkeiten wirken überall gleich.** In Missionen und gegen den Bot taten viele nichts und
  verbrauchten trotzdem den Zug (17 Fähigkeiten von 11 Helden).
- **Doppelklick bringt keinen zweiten Angriff mehr.** Auch „Boss starten“ und „Wiederbeleben“
  zählen nur einmal.
- Verstärkungen für **Triple Arrow** und **Zehn-Ringe-Wucht** erhöhen jetzt wirklich den Schaden.
- Nachteile gelten jetzt auch: Nach **Unibeamstrahl**, **4. Wand brechen** und **Schrumpfen**
  macht dein nächster Angriff 5 Schaden weniger, so wie es dasteht.
- **Heilsperren** (Chaos-Sturm, Hex-Fluch) stoppen auch Regeneration.
- Fallen beide im selben Zug, gewinnt, **wer angegriffen hat** (vorher immer der Herausforderer).
- Sieben Kartentexte sagen jetzt genau, was passiert: Sternenflug, S.H.I.E.L.D. Verstärkung,
  Kraftfeld-Infiltration, Ruf des Donners, Taktische Analyse, Taktisches Manöver, Zepter-Stoß.

## 🎯 Missionen
- Mit **mehr als 25 Helden** kannst du jetzt blättern und jeden auswählen.
- **Betäubung** wirkt auch auf dich. Fisk Rechte-Hands „Kopfstoß“ macht 25 statt 0 Schaden, und
  Kingpin heilt sich wirklich durch „Gekaufte Informationen“. **„Goldener Käfig“ ist dadurch
  spürbar schwerer.**
- Die Belohnung steht für jede Tagesmission fest. Neu aufrufen ändert sie nicht mehr.
- Vor dem Start kannst du eine Mission **kostenlos abbrechen**. Abgelehnte Missionen räumen
  ihren Thread auf.
- Nach einer Boss-Niederlage bleibt „Wiederbeleben“ gültig, auch nach Stunden.
- `/täglich` und das Missionslimit setzen sich nicht mehr gegenseitig zurück.

## 🤝 Einladungen
- Bei `/eingeladen` kannst du **nach jedem Mitglied suchen**, nicht nur unter 25 zufälligen.
- Jede Person zählt je Server **nur einmal** als eingeladen.
- Ist die Bestätigung verschwunden, ruf den Befehl einfach noch einmal auf.

## 🔄 Neustarts
- Laufende Kämpfe, Missionen und Einladungen überstehen einen Neustart, auch wenn Discord
  gerade Probleme hat.
- War der Bot länger aus, kommt nur **eine** Erinnerung statt vier.
- Nimmt Discord den Start eines Kampfs nicht an, ist **nichts verbraucht**: Mission und Unit
  kommen zurück, und der Knopf bleibt für einen neuen Versuch stehen.

---

# 🔧 Für Admins

## Bitte einmal einstellen
- **`KARTENBOT_VERTRAUTE_SERVER`** in der `.env`: IDs deiner eigenen Server, mit Komma getrennt.
  Sammlungen gelten auf allen Servern gemeinsam. Ohne diese Liste kann sich der Besitzer jedes
  Servers, auf dem der Bot ist, selbst Karten und Dust geben.

## Behoben
- „DB backup“ enthält jetzt alle Daten (vorher fehlten die neuesten) und kommt als ZIP.
- „Karte entziehen“ trifft auch einzelne Styles, die Suche im Panel funktioniert, „Kartengruppe
  wegnehmen“ fragt vorher und zählt richtig.
- Lange Ergebnislisten verschwinden nicht mehr.
- „Nur sichtbar“ gilt auch für Admins, wenn es ausdrücklich eingestellt ist.
- „User löschen“ entfernt auch Designs, Einladungszähler und Belohnungen.
- Rollen auf Zeit werden bei einer Discord-Störung später erneut entfernt.
- Der Excel-Export enthält richtige Discord-IDs.
- Die Kartenprüfung (auch im Karteneditor der Website) erkennt jetzt Tippfehler in Feldnamen,
  fehlende Werte und „40 statt 0.4“. Vorher wirkte so eine Fähigkeit im Kampf einfach nicht.

## Neuer Schalter (standardmäßig aus)
In vier von fünf Operationen benutzen die Gegner 35 ihrer 64 Attacken nie. Mit
`mission_enemies_use_all_attacks = True` in `namenconfig.py` nutzen sie alle.

So oft schafft ein einfacher Spieler (immer die stärkste Attacke) die Mission. Jeder Wert aus 68
nachgestellten Missionen mit allen 34 Helden, „voll“ heißt voll verbesserte Karte:

| Operation | Wellen 1–3, unverbessert | | | Ganze Mission, voll | | |
|---|---|---|---|---|---|---|
| | v2.5.0 | v2.5.1 | Schalter an | v2.5.0 | v2.5.1 | Schalter an |
| Gebrochene Zeitlinie | 43 % | 41 % | 41 % | 97 % | 97 % | 97 % |
| Technischer Kollaps | 53 % | 57 % | 71 % | 97 % | 96 % | 93 % |
| Grüner Terror | 69 % | 65 % | 82 % | 72 % | 75 % | 57 % |
| **Goldener Käfig** | **75 %** | **19 %** | 51 % | **38 %** | **6 %** | 7 % |
| Hexenfeuer | 34 % | 37 % | 54 % | 35 % | 34 % | 13 % |

„Goldener Käfig“ war vorher nur durch zwei Fehler so leicht. Mit 75 statt 115 Leben für Fisk
Rechte-Hand und 185 statt 215 für Kingpin (`mission_enemies.py`) wäre er etwa so schwer wie vorher.

## Ausliefern
1. **Bot:** im Bot-Manager holen und neu starten. Die neue Tabelle legt er selbst an.
2. **Backend (Web 1.5.1):** Portainer → *local* → Stacks → `kartenbot-web` → *Pull and redeploy*
   → *Update*.
3. **Oberfläche:** `web/static/` als ZIP in WebHafen über „ZIP hochladen“ laden und beide Fragen mit
   OK bestätigen, dann Strg+F5.
4. **Altes Dashboard (Port 7859):** in Portainer stoppen. Kartenbot Web kann seit 1.5.0 alles, was es
   konnte. Mit seiner alten Einstellung kann es die Datenbank sperren, dann startet der Bot nicht mehr.
   Wer es behalten will, legt den Stack mit der neuen `website/docker-compose.yml` neu an und gibt
   `KARTENBOT_DIR` an.
