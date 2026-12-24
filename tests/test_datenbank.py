"""Ein Datenbank-Block nach dem anderen.

Der Bot benutzt für alles dieselbe Verbindung. Bis v2.5.0 konnten sich zwei
Funktionen darin überlappen: Die eine prüfte noch, während die andere schon
eintrug, und ein ``rollback`` verwarf halbfertige Änderungen einer fremden
Funktion mit.
"""
from __future__ import annotations

import ast
import asyncio
import unittest
from pathlib import Path

from services import db as db_modul
from tests.db_hilfe import MitEigenerDatenbank

PROJEKT = Path(__file__).resolve().parent.parent


class ReihenfolgeTests(MitEigenerDatenbank):
    async def _erhoehe(self) -> None:
        """Lesen, warten, schreiben: geht nur gut, wenn sich die Blöcke nicht überlappen."""
        async with db_modul.db_context() as db:
            cursor = await db.execute("SELECT amount FROM user_units WHERE user_id = 1")
            zeile = await cursor.fetchone()
            await asyncio.sleep(0)
            await db.execute(
                "INSERT INTO user_units (user_id, amount) VALUES (1, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET amount = excluded.amount",
                ((zeile[0] if zeile else 0) + 1,),
            )
            await db.commit()

    async def test_bloecke_ueberlappen_sich_nicht(self) -> None:
        await asyncio.gather(*(self._erhoehe() for _ in range(25)))
        self.assertEqual((await self.zeile("SELECT amount FROM user_units WHERE user_id = 1"))["amount"], 25)

    async def test_fehler_verwirft_nur_den_eigenen_block(self) -> None:
        async def kaputt() -> None:
            async with db_modul.db_context() as db:
                await db.execute("INSERT INTO user_units (user_id, amount) VALUES (2, 99)")
                raise RuntimeError("absichtlich")

        with self.assertLogs(level="ERROR"):
            ergebnisse = await asyncio.gather(kaputt(), self._erhoehe(), kaputt(), return_exceptions=True)
        self.assertEqual([type(e).__name__ for e in ergebnisse], ["RuntimeError", "NoneType", "RuntimeError"])
        self.assertIsNone(await self.zeile("SELECT amount FROM user_units WHERE user_id = 2"))
        self.assertEqual((await self.zeile("SELECT amount FROM user_units WHERE user_id = 1"))["amount"], 1)

    async def test_abgebrochener_zugriff_gibt_die_datenbank_wieder_frei(self) -> None:
        drin = asyncio.Event()

        async def haengt() -> None:
            async with db_modul.db_context() as db:
                await db.execute("INSERT INTO user_units (user_id, amount) VALUES (3, 1)")
                drin.set()
                await asyncio.sleep(60)

        aufgabe = asyncio.create_task(haengt())
        await drin.wait()
        aufgabe.cancel()
        await asyncio.gather(aufgabe, return_exceptions=True)
        self.assertIsNone(
            await asyncio.wait_for(self.zeile("SELECT amount FROM user_units WHERE user_id = 3"), timeout=5)
        )

    async def test_verschachtelte_bloecke_blockieren_sich_nicht_selbst(self) -> None:
        async def aussen() -> None:
            async with db_modul.db_context():
                await self._erhoehe()

        await asyncio.wait_for(aussen(), timeout=5)
        self.assertEqual((await self.zeile("SELECT amount FROM user_units WHERE user_id = 1"))["amount"], 1)


class NichtImBlockWartenTests(unittest.TestCase):
    """Wer im Block auf Discord wartet, hält so lange alle anderen Zugriffe auf."""

    def test_kein_warten_auf_etwas_anderes_als_die_datenbank(self) -> None:
        dateien = [PROJEKT / "bot.py"]
        for ordner in ("services", "botcommands", "botcore"):
            dateien += sorted((PROJEKT / ordner).rglob("*.py"))
        bloecke, funde = 0, []
        for datei in dateien:
            baum = ast.parse(datei.read_text(encoding="utf-8-sig"))
            for block in ast.walk(baum):
                if not isinstance(block, ast.AsyncWith):
                    continue
                if not any("db_context" in ast.unparse(teil.context_expr) for teil in block.items):
                    continue
                bloecke += 1
                namen = {ast.unparse(teil.optional_vars) for teil in block.items if teil.optional_vars}
                for knoten in ast.walk(block):
                    if not isinstance(knoten, ast.Await):
                        continue
                    ziel = ast.unparse(knoten.value)
                    # In Ordnung: db.…, cursor.… und Hilfsfunktionen, die die Verbindung bekommen.
                    argumente = getattr(knoten.value, "args", [])
                    if ziel.split(".")[0] in namen | {"cursor"} or (
                        argumente and ast.unparse(argumente[0]) in namen
                    ):
                        continue
                    funde.append(f"{datei.name}:{knoten.lineno} wartet auf {ziel[:80]}")
        self.assertGreater(bloecke, 100, "Der Test hat die Blöcke nicht gefunden")
        self.assertEqual(funde, [])


if __name__ == "__main__":
    unittest.main()
