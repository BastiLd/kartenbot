"""Kartenliste des Bots.

Es wird bewusst die echte Liste aus karten.py benutzt statt einer Kopie —
so kann die Website niemals eine Karte vergeben, die es im Spiel gar nicht
gibt, und neue Karten tauchen ohne Zutun auf.
"""
from __future__ import annotations

import sys
from functools import lru_cache

from . import config

if str(config.PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(config.PROJECT_ROOT))


@lru_cache(maxsize=1)
def _load() -> tuple[list[dict], object | None]:
    try:
        from karten import karten                                  # type: ignore
    except Exception:                                              # noqa: BLE001
        return [], None
    try:
        from services.card_variants import iter_card_variants      # type: ignore
    except Exception:                                              # noqa: BLE001
        iter_card_variants = None                                  # type: ignore
    return list(karten), iter_card_variants


def available() -> bool:
    cards, _ = _load()
    return bool(cards)


def catalog(aenderungen: dict[str, dict] | None = None) -> list[dict]:
    """Alle Karten mit ihren Varianten, aufbereitet für die Oberfläche.

    ``aenderungen`` (Kartenname -> geänderte Felder, siehe
    karteneditor.abweichungen()) legt sich über den Stand aus der Datei - so
    wie es der Bot mit seiner laufenden Liste auch tut.
    """
    cards, iter_variants = _load()
    out = []
    for card in cards:
        card = {**card, **(aenderungen or {}).get(card.get("name"), {})}
        entry = {
            "name": card.get("name"),
            "seltenheit": card.get("seltenheit"),
            "hp": card.get("hp"),
            "beschreibung": card.get("beschreibung"),
            "bild": card.get("bild"),
            # Alles, was der Editor zum Bearbeiten braucht. "wirkungen" sind
            # nur die Namen der Nebenwirkungen — bearbeitet werden sie nicht,
            # aber man soll sehen, dass es welche gibt.
            "angriffe": [
                {"name": a.get("name"),
                 "schaden": a.get("damage") or a.get("schaden"),
                 "info": a.get("info"),
                 "abklingzeit": a.get("cooldown_turns"),
                 "knopf": a.get("button_style") or "grey",
                 "standard": bool(a.get("is_standard_attack")),
                 "heilung": a.get("heal"),
                 "selbstschaden": a.get("self_damage"),
                 "wirkungen": [e.get("type") for e in (a.get("effects") or [])
                               if isinstance(e, dict) and e.get("type")]}
                for a in (card.get("attacks") or [])
            ],
            "varianten": [],
        }
        if iter_variants:
            try:
                for variant in iter_variants(card):
                    entry["varianten"].append({
                        "name": variant.get("name") if isinstance(variant, dict) else str(variant),
                        "nur_admin": bool(variant.get("admin_only")) if isinstance(variant, dict) else False,
                    })
            except Exception:                                      # noqa: BLE001
                pass
        out.append(entry)
    return out


@lru_cache(maxsize=1)
def _valid_names() -> set[str]:
    names: set[str] = set()
    for card in catalog():
        if card["name"]:
            names.add(str(card["name"]).strip().lower())
        for variant in card["varianten"]:
            if variant["name"]:
                names.add(str(variant["name"]).strip().lower())
    return names


def resolve(name: str) -> str | None:
    """Prüft einen Kartennamen gegen die echte Liste. Gibt die korrekt
    geschriebene Fassung zurück oder None, wenn es die Karte nicht gibt."""
    wanted = str(name or "").strip()
    if not wanted:
        return None
    if not available():
        # Ohne Kartenliste lieber nichts durchlassen, als Unsinn zu verbuchen.
        return None
    if wanted.lower() not in _valid_names():
        return None
    for card in catalog():
        if str(card["name"]).strip().lower() == wanted.lower():
            return str(card["name"])
        for variant in card["varianten"]:
            if str(variant["name"]).strip().lower() == wanted.lower():
                return str(variant["name"])
    return None


def rarities(aenderungen: dict[str, dict] | None = None) -> dict[str, list[str]]:
    gruppen: dict[str, list[str]] = {}
    for card in catalog(aenderungen):
        key = str(card.get("seltenheit") or "unbekannt").strip().lower()
        gruppen.setdefault(key, []).append(str(card["name"]))
    return gruppen
