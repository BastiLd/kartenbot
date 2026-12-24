"""Gibt es auf GitHub eine neuere Version dieser Website?

Verglichen wird mit web/VERSION auf dem Zweig main - aus genau dem Stand baut
GitHub auch das Image. Gefragt wird höchstens alle drei Stunden, und eine
fehlende Verbindung ist kein Fehler: Dann gibt es eben keinen Hinweis.
"""
from __future__ import annotations

import os
import re
import time

import httpx

from . import config

ADRESSE = os.getenv(
    "KARTENBOT_WEB_UPDATE_URL",
    "https://raw.githubusercontent.com/BastiLd/kartenbot/main/web/VERSION")
ALLE_SEKUNDEN = 3 * 3600

_stand: dict = {"am": 0.0, "neueste": ""}


def _teile(version: str) -> tuple[int, ...]:
    """1.10 ist neuer als 1.9 - als Text verglichen wäre es umgekehrt."""
    return tuple(int(teil) for teil in re.findall(r"\d+", version or "")[:3])


async def pruefe() -> dict:
    if time.time() - _stand["am"] > ALLE_SEKUNDEN:
        _stand["am"] = time.time()
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                antwort = await client.get(ADRESSE)
            text = antwort.text.strip()
            if antwort.status_code == 200 and re.fullmatch(r"\d+(\.\d+){1,2}", text):
                _stand["neueste"] = text
        except httpx.HTTPError:
            pass
    neueste = _stand["neueste"]
    return {"aktuell": config.VERSION, "neueste": neueste,
            "neu": _teile(neueste) > _teile(config.VERSION)}
