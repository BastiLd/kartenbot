"""Datenbank-Zugriff von Kartenbot Web.

Lesen läuft über eine eigene read-only-Verbindung — dem Bot kann dabei nichts
passieren, WAL erlaubt gleichzeitiges Lesen. Geschrieben wird über eine zweite
Verbindung, serialisiert über ein Lock. Alle Abfragen sind parametrisiert.
"""
from __future__ import annotations

import errno
import logging
import os
import shutil
import sqlite3
import stat
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config


class WebDBError(Exception):
    """DB-Fehler, wird als saubere Fehlermeldung an die Oberfläche gereicht."""


def _raeume_falsche_ordner(db_path: Path) -> None:
    """Nimmt leere Ordner weg, die wie die Nebendateien der Datenbank heißen.

    SQLite legt neben kartenbot.db noch -wal und -shm an und löscht sie wieder,
    sobald die Datenbank sauber geschlossen ist. Das alte Dashboard bindet die
    beiden einzeln ein. Startet es, während der Bot steht, fehlen sie gerade -
    und Docker legt an ihrer Stelle ORDNER an. Ab da öffnet niemand mehr die
    Datenbank, auch der Bot nicht ("unable to open database file"). An den
    Daten selbst ist dabei nichts kaputt.

    rmdir entfernt ausschließlich leere Ordner. Liegt wider Erwarten etwas
    darin, bleibt der Ordner stehen und die Meldung sagt, was zu tun ist.
    """
    for endung in ("-wal", "-shm"):
        ordner = Path(f"{db_path}{endung}")
        if not ordner.is_dir():
            continue
        try:
            ordner.rmdir()
        except FileNotFoundError:
            continue                    # eine andere Anfrage war schneller
        except OSError as exc:
            grund = "Er ist nicht leer" if exc.errno == errno.ENOTEMPTY else exc.strerror
            raise WebDBError(
                f"Neben der Datenbank des Bots liegt ein Ordner namens „{ordner.name}“. "
                "Solange es ihn gibt, geht die Datenbank nicht auf, auch beim Bot nicht. "
                f"Das Backend konnte ihn nicht entfernen: {grund}.") from exc
        logging.warning("Leeren Ordner %s entfernt, er hat die Datenbank blockiert. "
                        "Vermutlich stammt er vom alten Dashboard.", ordner)


def _lage(db_path: Path) -> str:
    """Wie sieht es im Ordner der Datenbank aus? Nur fürs Protokoll."""
    zeilen = []
    for pfad in (db_path.parent, db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        try:
            info = pfad.stat()
        except OSError as exc:
            zeilen.append(f"  {pfad}: {exc.strerror}")
            continue
        zeilen.append(f"  {pfad}: {stat.filemode(info.st_mode)} {info.st_uid}:{info.st_gid}, "
                      f"{info.st_size} Bytes")
    schreibbar = "ja" if os.access(db_path.parent, os.W_OK) else "nein"
    frei = shutil.disk_usage(db_path.parent).free // 1024 ** 2
    zeilen.append(f"  Ordner beschreibbar: {schreibbar}, frei: {frei} MB")
    return "\n".join(zeilen)


def _nicht_offen(exc: sqlite3.Error) -> WebDBError:
    db_path = Path(config.DB_PATH)
    logging.error("Datenbank geht nicht auf: %s\n%s", exc, _lage(db_path))
    return WebDBError(f"Die Datenbank des Bots lässt sich nicht öffnen ({exc}). "
                      "Mehr dazu steht in Portainer im Protokoll von „kartenbot-web“.")


def _connect(readonly: bool) -> sqlite3.Connection:
    db_path = Path(config.DB_PATH)
    if not db_path.exists():
        raise WebDBError(f"Datenbank nicht gefunden: {db_path}")
    _raeume_falsche_ordner(db_path)
    if readonly:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5.0)
    else:
        con = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        if not readonly:
            con.execute("PRAGMA busy_timeout = 10000")
            con.execute("PRAGMA foreign_keys = ON")
        # connect() fasst die Datei noch gar nicht richtig an. Erst dieser
        # Zugriff zeigt, ob sie wirklich aufgeht - sonst käme der Fehler
        # irgendwo mitten in einer Abfrage hoch.
        con.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error:
        con.close()
        raise
    con.row_factory = sqlite3.Row
    return con


_write_lock = threading.Lock()


@contextmanager
def read_connection():
    try:
        con = _connect(readonly=True)
    except sqlite3.Error as exc:
        raise _nicht_offen(exc) from exc
    try:
        yield con
    finally:
        con.close()


@contextmanager
def write_connection():
    with _write_lock:
        try:
            con = _connect(readonly=False)
        except sqlite3.Error as exc:
            raise _nicht_offen(exc) from exc
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


# Spalten, deren Inhalt eine Discord-ID ist. Sie muessen als Text zum Browser,
# niemals als Zahl - siehe _ids_als_text().
_ID_SPALTEN = ("user_id", "guild_id", "channel_id", "thread_id", "role_id",
               "actor_id", "target_id", "actor_user_id", "target_user_id",
               "message_id", "inviter_id", "invitee_id", "session_id")


def _ids_als_text(zeile: dict) -> dict:
    """Wandelt Discord-IDs in Text um, bevor sie den Browser erreichen.

    Der Bot legt IDs als Zahl ab. JavaScript rechnet aber nur mit 53 Bit genau,
    und eine Discord-ID braucht mehr. Aus 965593518745731152 wird im Browser
    stillschweigend 965593518745731200 - eine falsche ID, mit der weder ein
    Name gefunden noch eine Aktion ausgefuehrt werden kann.

    Deshalb hier zentral: was nach einer ID aussieht, geht als Text raus.
    """
    for spalte in _ID_SPALTEN:
        wert = zeile.get(spalte)
        if isinstance(wert, int):
            zeile[spalte] = str(wert)
    return zeile


def fetch_all(con: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    try:
        return [_ids_als_text(dict(r)) for r in con.execute(sql, params).fetchall()]
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if "no such table" in msg or "no such column" in msg:
            return []
        raise


def fetch_one(con: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    rows = fetch_all(con, sql, params)
    return rows[0] if rows else None


def scalar(con: sqlite3.Connection, sql: str, params: tuple = (), default=0):
    row = fetch_one(con, sql, params)
    if not row:
        return default
    value = next(iter(row.values()), default)
    return default if value is None else value
