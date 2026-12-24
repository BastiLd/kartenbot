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


def catalog() -> list[dict]:
    """Alle Karten mit ihren Varianten, aufbereitet für die Oberfläche.

    Der Stand aus karten.py — ohne die Änderungen, die über die Website
    gespeichert wurden. Für die Anzeige im Editor: `catalog_aktuell()`.
    """
    cards, iter_variants = _load()
    return [_eintrag(card, iter_variants) for card in cards]


def catalog_aktuell(aenderungen: dict[str, dict]) -> list[dict]:
    """Wie `catalog()`, aber mit den gespeicherten Änderungen darüber gelegt.

    So sieht der Editor, was der Bot wirklich benutzt. Ohne das zeigte er
    immer karten.py, und wer eine Karte zweimal speicherte, überschrieb still
    die erste Änderung. ``aenderungen`` ist Kartenname -> gespeicherte Felder
    (dasselbe, was der Bot in card_store.anwenden() auflegt).
    """
    cards, iter_variants = _load()
    out = []
    for card in cards:
        aenderung = aenderungen.get(str(card.get("name"))) or {}
        out.append(_eintrag({**card, **aenderung} if aenderung else card, iter_variants))
    return out


def _eintrag(card: dict, iter_variants) -> dict:
    entry = {
        "name": card.get("name"),
        "seltenheit": card.get("seltenheit"),
        "hp": card.get("hp"),
        "beschreibung": card.get("beschreibung"),
        "bild": card.get("bild"),
        # Bilder der alternativen Designs; "" heisst, es gibt das Design nicht.
        "bild_2": card.get("bild_2") or "",
        "bild_3": card.get("bild_3") or "",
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
                    "name": variant.get("variant_id"),
                    "anzeige": variant.get("display_name"),
                    "nur_admin": bool(variant.get("admin_only")),
                })
        except Exception:                                      # noqa: BLE001
            pass
    return entry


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


def bestandsname(name: str) -> str:
    """Der Name, unter dem der Bot eine Karte im Bestand führt.

    Bei Karten mit Varianten ist das nicht der Grundname: „Iron-Man“ liegt als
    „Standard_Iron-Man“ im Bestand. Dieselbe Umrechnung wie in services/user_data.py.
    """
    try:
        from services.card_variants import normalize_owned_card_name  # type: ignore
    except Exception:                                              # noqa: BLE001
        return name
    return normalize_owned_card_name(name)


def alter_bestandsname(bestand: str) -> str | None:
    """Der Grundname, unter dem dieselbe Karte früher verbucht wurde, falls er
    vom heutigen Bestandsnamen abweicht."""
    for card in catalog():
        grundname = str(card["name"])
        if grundname != bestand and bestandsname(grundname) == bestand:
            return grundname
    return None


def rarities() -> dict[str, list[str]]:
    gruppen: dict[str, list[str]] = {}
    for card in catalog():
        key = str(card.get("seltenheit") or "unbekannt").strip().lower()
        gruppen.setdefault(key, []).append(str(card["name"]))
    return gruppen
