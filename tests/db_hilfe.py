"""Eigene, leere Datenbank für jeden Test.

Die Tests sind als ``unittest`` geschrieben, damit sie auch in der CI laufen
(dort startet ``python -m unittest discover``, das reine pytest-Funktionen
überspringt). ``services.db.DB_PATH`` zeigt währenddessen auf eine Datei in
einem Wegwerf-Ordner, die echte ``kartenbot.db`` wird nie angefasst.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services import db as db_modul


class MitEigenerDatenbank(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await db_modul.close_db()
        self._ordner = tempfile.TemporaryDirectory(prefix="kartenbot-test-", ignore_cleanup_errors=True)
        self._alter_pfad = db_modul.DB_PATH
        db_modul.DB_PATH = str(Path(self._ordner.name) / "test.db")
        await db_modul.init_db()

    async def asyncTearDown(self) -> None:
        await db_modul.close_db()
        db_modul.DB_PATH = self._alter_pfad
        self._ordner.cleanup()

    async def zeile(self, sql: str, *werte) -> dict | None:
        async with db_modul.db_context() as db:
            cursor = await db.execute(sql, werte)
            gefunden = await cursor.fetchone()
        return dict(gefunden) if gefunden is not None else None

    async def schreibe(self, sql: str, *werte) -> None:
        async with db_modul.db_context() as db:
            await db.execute(sql, werte)
            await db.commit()
