def join_lines_within(lines: list[str], limit: int) -> str:
    """Zeilen zusammenfügen, höchstens ``limit`` Zeichen. Was nicht passt, wird gezählt.

    Discord lehnt zu lange Nachrichten ganz ab. Der Admin sah dann gar kein Ergebnis,
    obwohl die Karten längst vergeben waren.
    """
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    room = limit - len("\n… und 99999 weitere Zeilen")
    kept: list[str] = []
    used = 0
    for line in lines:
        used += len(line) + (1 if kept else 0)
        if used > room:
            break
        kept.append(line)
    if not kept:
        return text[: max(0, limit - 2)] + " …"
    return "\n".join([*kept, f"… und {len(lines) - len(kept)} weitere Zeilen"])


MAINTENANCE_ACTIVE = "⛔ Der Bot ist gerade im Wartungsmodus. Bitte später erneut versuchen."
SERVER_ONLY = "❌ Nur in Servern verfügbar."
PARTICIPANTS_OR_ADMINS_ONLY = "Nur Teilnehmer oder Admins können antworten."
CLOSE_PERMISSION_DENIED = "❌ Keine Berechtigung zum Schließen."
BUG_FORM_NOT_CONFIGURED = "❌ Bug-Formular ist noch nicht konfiguriert."
DM_DISABLED = "❌ Ich kann dir keine DM senden. Bitte aktiviere DMs für diesen Server."
DM_LOG_SEND_FAILED = "❌ Beim Senden des Kampf-Logs per DM ist ein Fehler aufgetreten."
THREAD_CLOSING = "🔒 Thread wird geschlossen..."
