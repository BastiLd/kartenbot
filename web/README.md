# Kartenbot Web

Die Website zur Steuerung des Kartenbots. Seit Version 1.5.0 kann sie auch alles, wofür
es bisher das zweite Dashboard unter `website/` (Port 7859) brauchte.

## Was sie kann

| Bereich | Inhalt |
|---|---|
| **Übersicht** | Zustand des Bots, Laufzeit, Fehler der letzten 24 Stunden, wichtigste Zahlen |
| **Live-Betrieb** | Laufende Sitzungen, Threads, Timer, Handelsposten und offene Anfragen — beenden, abhaken, aufräumen |
| **Spieler** | Karten, Infinitydust **und Units** geben oder nehmen, Seltenheits-Pakete, Spielerkarte mit Kämpfen, Siegquote, Vorlieben, Missionen und Verlauf |
| **Karten** | Der komplette Katalog mit Angriffen und Varianten, durchsuchbar |
| **Statistiken** | Befehle, Helden, Angriffe, Siegquoten, Kartenverteilung, Aktivität nach Uhrzeit |
| **Rollen & Mitglieder** | Jede Rolle unterhalb der Bot-Rolle vergeben, einzeln oder in Massen, mit Trockenlauf, Rechte-Übersicht, Rollen auf Zeit und Verlauf |
| **Server-Analyse** | Chat-Verlauf auswerten und Mitglieder einordnen (Meme-Typ, der Lustige, Helfer, Nachteule, stiller Mitleser …) |
| **Bot-Steuerung** | Wartungsmodus, Alpha, Beta, Kanalfreigaben |
| **Protokolle** | Bot-Log mit Stufen und Suche, alle Aktionen der Website, Infinitydust-Buchungen, Verlauf des alten Dashboards |
| **Einstellungen** | Zugang, Netzbereiche, Ollama samt Modell-Finder, Ausführungsart, Darstellung |

## Zugang — drei Schlösser hintereinander

1. **Passwort** (`WEB_PASSWORD`). Ohne gesetztes Passwort bleibt die Seite komplett gesperrt.
2. **Discord-Login.** Standard-Besitzer ist die im Bot hinterlegte ID. Ist keine gesetzt,
   beansprucht der **erste erfolgreiche Login** den Zugang dauerhaft. Zurücksetzen in den
   Einstellungen.
3. **Netzstufe.**
   - *Heimnetz* → darf alles, auch Rollen vergeben, Kick und Bann.
   - *VPN (Tailscale)* → darf alles außer diesen kritischen Aktionen.
   - *Von außen* → gar nichts.

   Bei mehreren Zwischenstationen zählt immer die **schwächste** Stufe der ganzen Kette.
   Ein gefälschter `X-Forwarded-For` kann die Stufe deshalb nie anheben, nur senken.

### Discord-Login einrichten

1. Im [Discord-Entwicklerportal](https://discord.com/developers/applications) die Anwendung des
   Bots öffnen, dann *OAuth2*. *Client ID* kopieren und mit *Reset Secret* ein *Client Secret*
   erzeugen.
2. Dort unter *Redirects* die Adresse eintragen, unter der du die Seite öffnest, mit
   `/api/auth/discord/callback` dahinter, zum Beispiel
   `http://192.168.68.10:8012/api/auth/discord/callback`. Sie muss genau stimmen. Wer die Seite
   zusätzlich über Tailscale öffnet, trägt auch diese Adresse ein. Dann speichern.
3. In Portainer beim Stack `kartenbot-web` unter *Environment variables* `DISCORD_CLIENT_ID` und
   `DISCORD_CLIENT_SECRET` setzen, dann *Pull and redeploy* → *Update*. Mit
   `WEB_SESSION_SECRET` (langer Zufallstext) bleibt man auch nach einem Neustart angemeldet.

Klappt es nicht, die beiden Discord-Werte wieder leeren: Dann reicht das Passwort allein.

## Wie die Website mit dem Bot spricht

Reine Datenbank-Arbeit (Karten, Währung, Statistiken, Schalter) erledigt die Website selbst —
mit derselben Buchungslogik wie `services/user_data.py`, damit beide Seiten nie auseinanderlaufen.

Alles, was **Discord** anfassen muss, legt sie als Auftrag in der Tabelle `web_jobs` ab. Der Bot
holt ihn im Sekundentakt ab und führt ihn aus. Dadurch gelten automatisch seine Rechteprüfungen,
die Rangordnung der Rollen und die Wiederholung bei Discord-Sperren. In den Einstellungen lässt
sich stattdessen **Direkt** wählen — dann spricht die Website selbst mit Discord.

## Datenschutz bei der Verlaufs-Analyse

Nachrichteninhalte werden **ausschließlich im Arbeitsspeicher** verarbeitet und sofort verworfen.
Gespeichert werden nur Kennzahlen und Einordnungen (`Bilder-Anteil 41 %`, `Meme-Typ`) — nie ein
Nachrichtentext, nie ein Zitat, nie ein Dateiname.

Jede Einordnung trägt ihre Begründung mit sich, damit nachvollziehbar bleibt, warum jemand als
etwas eingestuft wurde.

## Starten

### Örtlich, mit Doppelklick

Datei `Kartenbot-Web starten.bat` im Projektordner. Beim ersten Mal richtet sie sich selbst ein.

### Als Docker-Container

```bash
docker compose -f web/docker-compose.yml up -d --build
```

### Über WebHafen

1. Container wie oben starten (Port 8090).
2. In WebHafen eine neue Website anlegen, Typ **Statisch**.
3. Bei **API-Ziel** die Adresse des Backends eintragen, z. B. `192.168.68.10:8090`.
4. Den Inhalt von `web/static/` in die Website hochladen.

Oberfläche und Backend laufen dann unter **einer** Adresse — dadurch entfallen die typischen
Browser-Probleme, und es muss nur ein Port freigegeben werden.

## Einstellungen

Pflicht ist nur `WEB_PASSWORD`. Alles Weitere steht in `.env.example`. Werte, die du im Betrieb
ändern willst (Ollama-Adresse, Modell, Wortliste, Netzbereiche, Ausführungsart), stellst du
direkt in der Oberfläche ein — sie landen in der Tabelle `web_settings`.

## Neue Tabellen

Rein additiv, bestehende Tabellen des Bots bleiben unberührt:

`web_settings`, `web_auth`, `web_jobs`, `web_audit`, `guild_feature_toggles`,
`scan_runs`, `member_profiles`, `mod_events`, `role_grants`, `web_discord_cache`

## Tests

```bash
python -m pytest tests/test_web_dashboard.py tests/test_web_betrieb.py tests/test_web_oberflaeche.py tests/test_web_server_fixes.py tests/test_auslieferung.py
```

Prüft Wortliste, Einordnungslogik, Nachrichtenauswertung, die Rangordnung der Rollen, den
Live-Betrieb, das Bot-Log, die Spielerkarte und dass Oberfläche und Backend dieselbe Version tragen.
Die Tests der Oberfläche brauchen Node.
