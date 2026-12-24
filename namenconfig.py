# ============================================================
# namenconfig.py — globale Feature-Toggles für v2.3.0
# Änderungen wirken nach Bot-Neustart.
# ============================================================

# ------------------------------------------------------------
# boss_switch_enabled
# ------------------------------------------------------------
# Wirkung: Steuert die Frage „Held wechseln?" vor Boss-Kämpfen.
# True  -> Spieler bekommt vor jedem Boss eine Auswahl aus
#          ALLEN seinen Karten, kann frisch starten.
# False -> Keine Frage, Boss-Kampf startet direkt mit der
#          aktuellen Mission-Karte.
# Erlaubt: True | False
# Default: True
# Beispiel ON  : "Wähle deinen Helden für den Boss-Kampf:"
# Beispiel OFF : (kein Menü; Mission-Karte tritt direkt an)
boss_switch_enabled = True

# ------------------------------------------------------------
# name_normalization_enabled
# ------------------------------------------------------------
# Wirkung: Markdown-aktive Zeichen in Benutzernamen (_, *, ~,
#          `, >, |) werden in Embeds, Buttons, Selects und
#          Pings so dargestellt, dass sie als wörtliche Zeichen
#          sichtbar bleiben (nicht als Markdown interpretiert).
# Erlaubt: True | False
# Default: True
# Beispiel ON  : MFU-_-is_da   (Zeichen sichtbar wie eingegeben)
# Beispiel OFF : MFU-\_-is\_da (Backslashes sichtbar / Italic)
name_normalization_enabled = True

# ------------------------------------------------------------
# mission_enemies_use_all_attacks
# ------------------------------------------------------------
# Wirkung: Welche Attacken Gegner und Bosse in Missionen benutzen.
# False -> Wie bisher: In vier der fünf Operationen nehmen sie immer
#          die Attacke mit dem höchsten Schaden. Schilde, Heilungen,
#          Blendungen und Schwächungen kommen dort nie vor, obwohl
#          sie in der Gegner-Vorschau stehen.
# True  -> Fähigkeiten kommen vor dem Standardangriff, sobald sie
#          bereit sind. Gemessen: Die Wellen 1 bis 3 werden dadurch
#          leichter (viele Fähigkeiten machen weniger Schaden), Green
#          Goblin und Agatha schwerer. Zahlen stehen in
#          docs/releases/release_notes_v2.5.1.md.
# Erlaubt: True | False
# Default: False
mission_enemies_use_all_attacks = False

# ------------------------------------------------------------
# Platzhalter — NOCH NICHT AKTIV in v2.3.0
# ------------------------------------------------------------
# Wird in einem späteren Update aktiviert. Für die Karten-Namen
# gibt es derzeit keine bekannten Markdown-Probleme. Der Block
# bleibt auskommentiert, damit du später nur das `#` entfernen
# musst.
#
# card_name_normalization_enabled = False
