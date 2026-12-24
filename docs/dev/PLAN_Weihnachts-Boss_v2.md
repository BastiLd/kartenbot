# Plan: Weihnachts-Boss, Fassung 2

> Stand 23.12.2026. Ersetzt `PLAN_Weihnachts-Boss.md` vom 28.11. Deine Entscheidungen von damals gelten weiter:
> unter 20 Spieler, 3 bis 7 Tage, eine einzige Boss-Nachricht, nichts wird vollgespammt.
> Neu sind **gemessene** Schadenswerte, eine Tabelle für die Boss-Lebenspunkte und die Bausteine, die es seit
> Bot 2.5.1 schon gibt. Voraussetzung ist Bot 2.5.1.

## 1. So fühlt es sich im Discord an

- **Eine Nachricht** in einem eigenen Kanal, die der Bot immer wieder ändert: Bild, Lebensbalken, Phase, Restzeit, beste Fünf.
- Knopf **„Angreifen“**: Du wählst Karte und Attacke, nur du siehst die Auswahl und dein Ergebnis.
- Darunter ein **Thread** zum Reden. Der Bot schreibt dort nur bei Phasenwechsel, Halbzeit und Ende.
- Jeder hat **3 Ladungen**, alle 8 Stunden kommt eine dazu (höchstens 3). Einmal am Tag reinschauen reicht also.

## 2. Was die Messung ergab

Gemessen mit der echten Würfelfunktion des Bots, alle 34 Helden, je Attacke 800 bis 6000 Würfe.

| | schwächster Held | mittlerer Held | stärkster Held |
|---|---|---|---|
| Beste Attacke, unverbessert | 15 (Star Lord) | 33 | 45 |
| Beste Attacke, voll verbessert | 18 | 35 | 49 |

- **Rechne mit 35 Schaden pro Treffer.** Der alte Plan nahm den Median *aller* Attacken (etwa 15 bis 24). Beim Boss
  nimmt aber jeder seine stärkste. Der Boss wäre nach einem Drittel der Zeit tot gewesen.
- **Deckel bei 60 statt „2 × Median“ (etwa 31).** Mit 31 wären 24 von 34 Helden gleich stark, die Kartenwahl wäre egal.
  60 greift nur bei vier seltenen Volltreffern (Cyclops, Thor, The Thing, She-Hulk).
- **Rangliste nach Treffern, erst bei Gleichstand nach Schaden.** Sonst gewinnt, wer die stärkste Karte gezogen hat, und
  nicht, wer am fleißigsten mitmacht.
- Verbesserte Karten machen nur etwa 2 bis 4 Schaden mehr. Neue Spieler sind also nicht im Nachteil.

## 3. Lebenspunkte des Bosses

`HP = erwartete Spieler × (3 + 3 × Tage) × 35 × 0,5`

| Erwartete Spieler | 3 Tage | 5 Tage | 7 Tage |
|---|---|---|---|
| 5 | 1.050 | 1.600 | 2.100 |
| 8 | 1.700 | 2.500 | 3.350 |
| 10 | 2.100 | 3.150 | 4.200 |
| 12 | 2.500 | 3.800 | 5.050 |
| 16 | 3.350 | 5.050 | 6.700 |

Durchgespielt mit gemischtem Verhalten (ein Viertel sehr fleißig, die Hälfte einmal am Tag, ein Viertel selten).
Das Verhalten ist meine Annahme, der Schaden ist gemessen:

| Es kommen … der erwarteten Spieler | Faktor 0,5 (Empfehlung) | Faktor 0,6 (alter Plan) |
|---|---|---|
| die Hälfte | 0 bis 6 % Siege | 0 % |
| drei Viertel | 51 bis 79 % | 8 bis 31 % |
| alle | 91 bis 100 %, etwa ein bis zwei Tage vor Schluss | 71 bis 98 %, meist kurz vor Schluss |

0,6 ist spannender, geht aber schief, sobald ein paar Leute über Weihnachten keine Zeit haben. Deshalb 0,5 und zusätzlich:

**Halbzeit-Prüfung.** Nach der halben Zeit rechnet der Bot hoch, ob es reicht. Wenn nicht, bekommt der Admin eine private
Nachricht mit einem Knopf „Boss schwächen“ und einem Vorschlag. Er schwächt nie von selbst. Im Thread steht dann etwas wie
„Der Boss taumelt, seine Rüstung bricht!“.

## 4. Regeln

1. **Jede Karte darf pro Tag nur einmal angreifen.** Wer mehr sammelt, hat mehr Auswahl, und niemand klickt sieben Tage
   dieselbe Attacke. Mit drei Karten kann man alle drei Ladungen nutzen (empfohlen, abschaltbar).
2. Es zählt nur der **direkte Schaden** samt Volltreffern und Verbesserungen. Gift, Schilde, Heilung und Betäubung haben beim
   Boss keine Wirkung. `finisher_below_hp` („unter X Leben sofort besiegt“) muss ausgeschlossen sein, sonst beendet eine
   Karte den Boss.
3. Phasen bei 66 % und 33 %: neuer Name, neue Farbe, Meldung im Thread. Keine neuen Regeln.
4. **Sieg** bei 0 Leben, **Flucht** nach Ablauf der Zeit.
5. Wer mindestens **einmal** trifft, bekommt die Grundbelohnung.

## 5. Belohnungen (Vorschlag, bitte bestätigen)

| Wer | Sieg | Flucht |
|---|---|---|
| Alle mit mindestens 1 Treffer | 10 Infinitydust + 1 Unit | 5 Infinitydust |
| Top 3 nach Treffern und der letzte Treffer | exklusives Karten-Design | nichts extra |
| Alle Teilnehmer (nur wenn gewünscht) | Event-Rolle | Event-Rolle |

## 6. Bausteine, die es jetzt schon gibt

| Gebraucht wird | Liegt in |
|---|---|
| Boss-Nachricht überlebt Neustart und Discord-Störung | Tabelle `durable_views`, `DurableView` mit `durable_exclusive = False`, `_restore_after_restart` |
| Niemand trifft doppelt durch Doppelklick | `_ein_klick_zur_zeit` in `bot.py` |
| Kartenwahl mit Blättern, Styles und Abbrechen | `OwnedCardSelectView` in `bot.py` (nur `_on_card_chosen` füllen) |
| Schaden wie im echten Kampf | `roll_attack_damage`, Verbesserungen über `get_card_buffs` |
| Treffer sauber verbuchen | `db_context` lässt immer nur einen Block arbeiten, dazu `UPDATE … SET hp = MAX(hp - ?, 0) … RETURNING hp` |
| Boss-Nachricht gedrosselt ändern | Muster `_update_battle_log_message` / `_write_battle_log` (merkt sich nur den neuesten Stand) |
| Belohnungen genau einmal | Tabelle `belohnungs_protokoll` |
| Admin-Befehle verstecken | `default_permissions`, geprüft in `tests/test_admin_befehle_versteckt.py` |

Neuer Code kommt in `weltboss_config.py`, `services/weltboss.py`, `botcommands/weltboss_admin.py` und
`botcommands/weltboss_view.py`. In `bot.py` steht nur die Anmeldung. Alles ist standardmäßig **aus**.

## 7. Schritte

1. Konfiguration und Tabellen (`weltboss`, `weltboss_treffer`).
2. Kern ohne Discord: Ladungen, Treffer, Phasen, Halbzeit, Ende. Tests: letzter Treffer, zwei Treffer gleichzeitig,
   Zeit abgelaufen, keine Ladung, Karte heute schon benutzt.
3. Nachricht mit Balken und Knopf, Kartenwahl, Ergebnis nur für den Spieler.
4. Admin: `/boss-starten` mit Vorschau und Bestätigung, `/boss-beenden`, `/boss-status`.
5. Ende und Belohnungen, auch wenn der Bot beim Ablauf aus war.
6. **Probelauf** auf dem Testserver: 200 Leben, 1 Stunde, einmal Neustart mittendrin.

Kann warten: Spieler-Befehl `/boss`, Website-Reiter, Schwäche des Tages, Gegenschlag.

## 8. Das brauche ich von dir

1. **Welcher Boss?** Name, Bild-Link, ein bis zwei Sätze Geschichte.
2. **Belohnungen** wie in Abschnitt 5? Welches Design ist das exklusive (Karte und Bild-Link)?
3. **Start und Dauer:** Vorschlag 25.12., 18 Uhr, 5 Tage. Der 24.12. ist nur mit Probelauf am selben Vormittag zu schaffen.
4. **Wie viele Spieler** erwartest du? Danach richten sich die Lebenspunkte.
5. **Event-Rolle:** ja oder nein? Wenn ja, muss sie unter der Bot-Rolle liegen.
6. **Kanal** für den Boss und **Testserver** für den Probelauf.
