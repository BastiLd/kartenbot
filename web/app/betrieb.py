"""Laufender Betrieb: Sitzungen, Threads, Timer, Handelsposten, Einladungen.

Dieser Teil steckte früher im getrennten Dashboard auf Port 7859. Er gehört
hierher, damit es nur noch eine Website gibt.

Gelesen wird über die Nur-Lese-Verbindung. Geschrieben wird so, wie es der Bot
selbst tut: Eine Sitzung bekommt den Status ``completed``, ein Thread den
Status ``deleted`` (siehe services/runtime_store.py).
"""
from __future__ import annotations

import time

from . import discordapi, sicherung
from .actions import ActionError
from .database import fetch_all, read_connection, scalar, write_connection

ALT_NACH_SEKUNDEN = 24 * 3600
OFFENE_SITZUNG = ("active", "running", "pending")
FERTIGER_THREAD = ("closed", "archived", "done", "finished", "deleted")


def _platzhalter(werte: tuple) -> str:
    return ",".join("?" for _ in werte)


def _als_text(zeilen: list[dict], *spalten: str) -> list[dict]:
    """IDs, die database.fetch_all() nicht kennt, ebenfalls als Text ausgeben."""
    for zeile in zeilen:
        for spalte in spalten:
            if zeile.get(spalte) is not None:
                zeile[spalte] = str(zeile[spalte])
    return zeilen


# ------------------------------------------------------------------ Lesen --
def uebersicht() -> dict:
    grenze = int(time.time()) - ALT_NACH_SEKUNDEN
    with read_connection() as con:
        sitzungen = fetch_all(
            con, "SELECT session_id, kind, guild_id, channel_id, thread_id, status, updated_at "
                 "FROM active_sessions ORDER BY updated_at DESC LIMIT 200")
        threads = fetch_all(
            con, "SELECT thread_id, guild_id, kind, status, updated_at "
                 "FROM managed_threads ORDER BY updated_at DESC LIMIT 200")
        timer = _als_text(fetch_all(
            con, "SELECT kind, battle_id, active_player_id, round_number, last_action_at "
                 "FROM afk_timers ORDER BY last_action_at DESC LIMIT 50"), "active_player_id")
        handelsposten = _als_text(fetch_all(
            con, "SELECT code, seller_id, card_name, preis, timestamp FROM tradingpost "
                 "ORDER BY timestamp DESC LIMIT 200"), "seller_id")
        kampfanfragen = _als_text(fetch_all(
            con, "SELECT id, guild_id, challenger_id, challenged_id, challenger_card, created_at "
                 "FROM fight_requests WHERE status = 'pending' "
                 "ORDER BY created_at DESC LIMIT 50"), "challenger_id", "challenged_id")
        einladungen = fetch_all(
            con, "SELECT id, inviter_id, invitee_id, created_at FROM invite_pending "
                 "WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50")
        zahlen = {
            "sitzungen_offen": scalar(
                con, "SELECT COUNT(*) FROM active_sessions WHERE status IN "
                     f"({_platzhalter(OFFENE_SITZUNG)})", OFFENE_SITZUNG),
            "threads_offen": scalar(
                con, "SELECT COUNT(*) FROM managed_threads WHERE status NOT IN "
                     f"({_platzhalter(FERTIGER_THREAD)})", FERTIGER_THREAD),
            "timer": scalar(con, "SELECT COUNT(*) FROM afk_timers"),
            "handelsposten": scalar(con, "SELECT COUNT(*) FROM tradingpost"),
        }
        # Dieselben Bedingungen wie beim Aufräumen: Der Knopf soll genau die
        # Zahl nennen, die er danach auch löscht.
        aufraeumbar = {
            was: scalar(con, f"SELECT COUNT(*) FROM {tabelle} WHERE {bedingung}",
                        werte(grenze))
            for was, (tabelle, bedingung, werte) in _AUFRAEUMEN.items()
        }
    return {"zahlen": zahlen, "aufraeumbar": aufraeumbar, "sitzungen": sitzungen,
            "threads": threads, "timer": timer, "handelsposten": handelsposten,
            "kampfanfragen": kampfanfragen, "einladungen": einladungen}


def personen(daten: dict) -> list[str]:
    """Alle Discord-IDs aus uebersicht(), für die ein Name gebraucht wird."""
    spalten = {"timer": ("active_player_id",), "handelsposten": ("seller_id",),
               "kampfanfragen": ("challenger_id", "challenged_id"),
               "einladungen": ("inviter_id", "invitee_id")}
    return [zeile[spalte] for liste, felder in spalten.items()
            for zeile in daten[liste] for spalte in felder if zeile.get(spalte)]


def dust_protokoll(limit: int = 100) -> list[dict]:
    """Währungsbuchungen von Hand, auch die aus dem Discord."""
    with read_connection() as con:
        return fetch_all(
            con, "SELECT actor_id, target_id, action, mode, requested_amount, applied_amount, "
                 "created_at FROM admin_dust_audit ORDER BY created_at DESC LIMIT ?",
            (int(limit),))


def altes_protokoll(limit: int = 100) -> list[dict]:
    """Was im früheren Dashboard geklickt wurde. Leer, wenn es nie lief."""
    with read_connection() as con:
        return fetch_all(
            con, "SELECT id, created_at, action, target, amount, detail FROM dashboard_audit "
                 "ORDER BY id DESC LIMIT ?", (int(limit),))


# -------------------------------------------------------------- Schreiben --
def sitzung_beenden(sitzung_id) -> dict:
    nummer = _nummer(sitzung_id, "Sitzung")
    with write_connection() as con:
        zeile = con.execute("SELECT status FROM active_sessions WHERE session_id = ?",
                            (nummer,)).fetchone()
        if not zeile:
            raise ActionError(f"Die Sitzung {nummer} gibt es nicht (mehr).")
        if zeile["status"] not in OFFENE_SITZUNG:
            raise ActionError(f"Die Sitzung {nummer} ist schon beendet.")
        con.execute("UPDATE active_sessions SET status = 'completed', updated_at = ? "
                    "WHERE session_id = ?", (int(time.time()), nummer))
    return {"session_id": str(nummer), "vorher": zeile["status"]}


async def thread_schliessen(thread_id, *, in_discord: bool) -> dict:
    """Einen Thread abhaken, auf Wunsch auch in Discord löschen.

    Erst Discord, dann die Datenbank: Lehnt Discord ab, bleibt der Eintrag
    stehen und es lässt sich noch einmal versuchen.
    """
    nummer = _nummer(thread_id, "Thread")
    with read_connection() as con:
        # Ohne diese Prüfung könnte man hier jeden beliebigen Kanal löschen.
        if not scalar(con, "SELECT COUNT(*) FROM managed_threads WHERE thread_id = ?",
                      (nummer,)):
            raise ActionError("Diesen Thread hat der Bot nicht angelegt.")
    schon_weg = False
    if in_discord:
        try:
            await discordapi.delete_channel(str(nummer))
        except discordapi.DiscordError as exc:
            if exc.status != 404:
                raise
            schon_weg = True
    jetzt = int(time.time())
    with write_connection() as con:
        con.execute("UPDATE managed_threads SET status = 'deleted', updated_at = ? "
                    "WHERE thread_id = ?", (jetzt, nummer))
        beendet = con.execute(
            "UPDATE active_sessions SET status = 'completed', updated_at = ? "
            f"WHERE thread_id = ? AND status IN ({_platzhalter(OFFENE_SITZUNG)})",
            (jetzt, nummer, *OFFENE_SITZUNG)).rowcount
    return {"thread_id": str(nummer), "in_discord": in_discord,
            "schon_weg": schon_weg, "sitzungen_beendet": beendet}


# was -> (Tabelle, Bedingung, Werte zur Zeitgrenze)
_AUFRAEUMEN = {
    "sitzungen": (
        "active_sessions",
        f"COALESCE(status, '') NOT IN ({_platzhalter(OFFENE_SITZUNG)}) "
        "OR COALESCE(updated_at, 0) < ?",
        lambda grenze: (*OFFENE_SITZUNG, grenze)),
    "threads": (
        "managed_threads",
        f"COALESCE(status, '') IN ({_platzhalter(FERTIGER_THREAD)}) "
        "OR COALESCE(updated_at, 0) < ?",
        lambda grenze: (*FERTIGER_THREAD, grenze)),
    "timer": ("afk_timers", "last_action_at < ?", lambda grenze: (grenze,)),
}


def aufraeumen(was: str, *, actor: str = "") -> dict:
    """Beendetes und alles, was seit 24 Stunden still steht, entfernen.

    Die Zeilen landen im Papierkorb. Steht doch einmal ein laufender Kampf
    darunter, lässt er sich so zurückholen.
    """
    if was not in _AUFRAEUMEN:
        raise ActionError("Das lässt sich nicht aufräumen. Möglich: "
                          + ", ".join(_AUFRAEUMEN))
    tabelle, bedingung, werte = _AUFRAEUMEN[was]
    parameter = werte(int(time.time()) - ALT_NACH_SEKUNDEN)
    with write_connection() as con:
        zeilen = con.execute(f"SELECT * FROM {tabelle} WHERE {bedingung}", parameter).fetchall()
        ablage = sicherung.lege_ab(
            art="aufgeraeumt", titel=f"Aufgeräumt: {was.capitalize()}", actor=actor, con=con,
            daten=[{"tabelle": tabelle, "zeile": dict(z)} for z in zeilen])
        con.execute(f"DELETE FROM {tabelle} WHERE {bedingung}", parameter)
    return {"entfernt": len(zeilen), "papierkorb_id": ablage}


def handelsposten_loeschen(code: str, *, actor: str = "") -> dict:
    code = str(code or "").strip()
    with write_connection() as con:
        zeile = con.execute("SELECT * FROM tradingpost WHERE code = ?", (code,)).fetchone()
        if not zeile:
            raise ActionError(f"Das Angebot „{code}“ gibt es nicht (mehr).")
        ablage = sicherung.lege_ab(
            art="handelsposten", titel=f"Angebot {code}: {zeile['card_name']}",
            betrifft=str(zeile["seller_id"]), actor=actor, con=con,
            daten=[{"tabelle": "tradingpost", "zeile": dict(zeile)}])
        con.execute("DELETE FROM tradingpost WHERE code = ?", (code,))
    return {"code": code, "karte": zeile["card_name"], "papierkorb_id": ablage}


def _nummer(wert, bezeichnung: str) -> int:
    text = str(wert or "").strip()
    if not text.isdigit() or int(text) <= 0:
        raise ActionError(f"Das ist keine gültige Nummer für: {bezeichnung}.")
    return int(text)
