"""Was auf den Server muss, steht vollständig in README_SERVER_UPLOAD.md."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _importe(datei: Path) -> set[str]:
    namen: set[str] = set()
    for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8-sig"))):
        if isinstance(knoten, ast.Import):
            namen |= {alias.name for alias in knoten.names}
        elif isinstance(knoten, ast.ImportFrom) and knoten.module and not knoten.level:
            namen |= {knoten.module, *(f"{knoten.module}.{alias.name}" for alias in knoten.names)}
    return namen


def _benoetigt(start: str) -> set[Path]:
    offen, gesehen = [ROOT / start], set()
    while offen:
        datei = offen.pop()
        if datei in gesehen:
            continue
        gesehen.add(datei)
        for name in _importe(datei):
            pfad = ROOT.joinpath(*name.split("."))
            offen += [ziel for ziel in (pfad.with_suffix(".py"), pfad / "__init__.py") if ziel.is_file()]
    return gesehen


class ServerUploadTests(unittest.TestCase):
    def test_anleitung_nennt_alles_was_der_bot_laedt(self) -> None:
        """Früher fehlten acht Module: Wer nach Anleitung hochlud, bekam beim Start nur einen Fehler."""
        anleitung = (ROOT / "README_SERVER_UPLOAD.md").read_text(encoding="utf-8")
        pflicht = anleitung.split("## Pflicht-Dateien und Ordner")[1].split("## Optional")[0]
        kurz = anleitung.split("## Kurzfassung")[1]
        dateien = _benoetigt("bot.py")
        self.assertIn(ROOT / "level_reward_config.py", dateien)
        ordner = {datei.relative_to(ROOT).parts[0] for datei in dateien if datei.parent != ROOT}
        self.assertIn("simulation", ordner)
        for teil in (pflicht, kurz):
            self.assertIn("alle `*.py`-Dateien", teil.replace("**", ""))
            for name in sorted(ordner):
                self.assertIn(f"`{name}/`", teil)


if __name__ == "__main__":
    unittest.main()
