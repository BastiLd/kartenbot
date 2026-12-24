"""Auswertung von bot.log.

Der Bot schreibt seine Meldungen in eine Textdatei. Von hinten gelesen ergibt
das ohne Datenbank eine gute Antwort auf „läuft alles rund?" — Fehler und
Warnungen der letzten 24 Stunden, plus die letzten Zeilen zum Nachlesen.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config

TZ = ZoneInfo(config.TIMEZONE)

# Beispiel: 2026-08-05 20:26:31,123 ERROR bot Beschreibung...
LINE = re.compile(
    r"^(?P<zeit>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})[.,]?\d*\s+"
    r"(?P<stufe>DEBUG|INFO|WARNING|ERROR|CRITICAL)\b\s*(?P<text>.*)$"
)
MAX_BYTES = 4 * 1024 * 1024   # nur das Ende der Datei lesen


def _tail(path: Path, limit: int = MAX_BYTES) -> list[str]:
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size > limit:
            handle.seek(size - limit)
            handle.readline()          # angeschnittene erste Zeile verwerfen
        raw = handle.read()
    return raw.decode("utf-8", errors="replace").splitlines()


def _eintraege(path: Path) -> list[dict]:
    """Alle Meldungen am Ende der Datei, älteste zuerst.

    Zeilen ohne Zeitstempel (Fehlerverläufe) gehören zur Meldung darüber.
    """
    out: list[dict] = []
    for line in _tail(path):
        match = LINE.match(line)
        if not match:
            if out:
                out[-1]["verlauf"] += line + "\n"
            continue
        stamp = match.group("zeit").replace("T", " ")
        try:
            moment = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
        except ValueError:
            continue
        out.append({"zeit": stamp, "epoch": int(moment.timestamp()),
                    "stufe": match.group("stufe"), "text": match.group("text"),
                    "verlauf": ""})
    if out:
        # Die Datei wurde beim letzten Eintrag zuletzt geändert. Weicht dessen
        # Uhrzeit um ganze Viertelstunden ab, schreibt der Bot in einer anderen
        # Zeitzone als eingestellt. Ohne diese Korrektur wäre „die letzten 24
        # Stunden" um diesen Abstand verschoben.
        abstand = int(path.stat().st_mtime) - out[-1]["epoch"]
        korrektur = round(abstand / 900) * 900
        # Eine Zeitzone macht höchstens 14 Stunden aus. Alles darüber heißt
        # nur, dass die Datei später noch einmal angefasst wurde.
        if korrektur and abs(korrektur) <= 14 * 3600:
            for entry in out:
                entry["epoch"] += korrektur
    return out


def read_log(limit: int = 300, level: str = "", search: str = "") -> dict:
    path = Path(config.LOG_PATH)
    if not path.exists():
        return {"verfuegbar": False, "pfad": str(path), "groesse": 0,
                "anzahl": {}, "treffer": 0, "zeilen": []}
    alle = _eintraege(path)
    anzahl: dict[str, int] = {}
    for entry in alle:
        anzahl[entry["stufe"]] = anzahl.get(entry["stufe"], 0) + 1
    stufen = {teil.strip().upper() for teil in level.split(",") if teil.strip()}
    needle = search.strip().lower()
    treffer = [e for e in alle
               if (not stufen or e["stufe"] in stufen)
               and (not needle or needle in f"{e['text']}\n{e['verlauf']}".lower())]
    return {"verfuegbar": True, "pfad": str(path), "groesse": path.stat().st_size,
            "anzahl": anzahl, "treffer": len(treffer),
            "zeilen": treffer[::-1][:limit]}


def health_from_log() -> dict:
    path = Path(config.LOG_PATH)
    if not path.exists():
        return {"verfuegbar": False, "pfad": str(path), "fehler_24h": 0, "warnungen_24h": 0,
                "letzte_fehler": []}

    grenze = time.time() - 86400
    neue = [e for e in _eintraege(path) if e["epoch"] >= grenze]
    fehler = [e for e in neue if e["stufe"] in ("ERROR", "CRITICAL")]
    return {
        "verfuegbar": True,
        "pfad": str(path),
        "groesse": path.stat().st_size,
        "fehler_24h": len(fehler),
        "warnungen_24h": sum(1 for e in neue if e["stufe"] == "WARNING"),
        "letzte_fehler": [{**e, "text": e["text"][:400], "verlauf": e["verlauf"][-2000:]}
                          for e in fehler[:-6:-1]],
    }
