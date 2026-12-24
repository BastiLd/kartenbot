"""Unter Windows darf nie eine übersetzte Kopie von bot.py entstehen.

ESET meldete sie als Python/DiscordBot.D, an zwei Tagen rund 150-mal, weil OneDrive
dieselbe Datei immer wieder hochladen wollte.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPORT_BOT = re.compile(r"^\s*(?:import bot\b|from bot import)", re.MULTILINE)
SPERRE = "import botcore.ohne_pyc"


class OhnePycTests(unittest.TestCase):
    def test_die_sperre_steht_vor_jedem_import_des_bots(self) -> None:
        dateien = [ROOT / "tests" / "conftest.py"]  # gilt für alle Tests
        for datei in [*ROOT.glob("*.py"), *(p for o in ("botcore", "botcommands", "services", "simulation", "scripts")
                                            for p in (ROOT / o).rglob("*.py"))]:
            if IMPORT_BOT.search(datei.read_text(encoding="utf-8-sig")):
                dateien.append(datei)
        self.assertGreater(len(dateien), 4)
        for datei in dateien:
            with self.subTest(datei=datei.name):
                text = datei.read_text(encoding="utf-8-sig")
                stelle = IMPORT_BOT.search(text)
                self.assertIn(SPERRE, text[: stelle.start()] if stelle else text)

    @unittest.skipUnless(os.name == "nt", "nur unter Windows gewollt")
    def test_python_legt_wirklich_nichts_an(self) -> None:
        """Mit einer harmlosen Ersatz-bot.py, damit der Test selbst keinen Alarm auslöst."""
        umgebung = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        with tempfile.TemporaryDirectory(prefix="ohne-pyc-") as ordner:
            projekt = Path(ordner)
            (projekt / "bot.py").write_text("x = 1\n", encoding="utf-8")
            (projekt / "botcore").mkdir()
            for name in ("__init__.py", "ohne_pyc.py"):
                shutil.copy(ROOT / "botcore" / name, projekt / "botcore" / name)

            def kopien(befehl: str) -> list[str]:
                subprocess.run([sys.executable, "-c", befehl], cwd=projekt, env=umgebung, check=True, timeout=60)
                return [p.name for p in projekt.glob("__pycache__/bot.*.pyc")]

            self.assertEqual(kopien(f"{SPERRE}; import bot"), [])
            self.assertEqual(len(kopien("import bot")), 1, "Ohne Sperre müsste eine entstehen, sonst prüft der Test nichts")


if __name__ == "__main__":
    unittest.main()
