"""Server-Seite der beiden Webseiten: ``web/`` (neu) und ``website/`` (alt).

Beide Ordner enthalten ein Paket namens ``app``. Damit sie im selben Prozess
nebeneinander laufen, werden sie hier unter eigenen Namen geladen. In der
Bot-Umgebung fehlen fastapi und httpx; was sie braucht, wird dort übersprungen.
"""
from __future__ import annotations

import ast
import asyncio
import importlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from db_hilfe import MitEigenerDatenbank
from services import card_validation, db as db_modul, web_jobs

ROOT = Path(__file__).resolve().parents[1]
MIT_FASTAPI = all(importlib.util.find_spec(name) for name in ("fastapi", "httpx"))
nur_mit_fastapi = unittest.skipUnless(MIT_FASTAPI, "fastapi/httpx gibt es nur in der Web-Umgebung")

SPIELER = 965593518745731152
SERVER = 1412345678901234567
HEIMNETZ = "192.168.68.20"
VPN = "100.70.1.2"


def _lade(seite: str, modul: str):
    """Lädt ``web/app/<modul>.py`` bzw. ``website/app/<modul>.py``."""
    paket = f"testseite_{seite}"
    # config.py übernimmt beim Laden eine örtliche .env in die Umgebung — das
    # soll nicht in andere Tests hineinwirken.
    with mock.patch.dict(os.environ):
        if paket not in sys.modules:
            ordner = ROOT / seite / "app"
            spec = importlib.util.spec_from_file_location(
                paket, ordner / "__init__.py", submodule_search_locations=[str(ordner)])
            geladen = importlib.util.module_from_spec(spec)
            sys.modules[paket] = geladen
            spec.loader.exec_module(geladen)
        return importlib.import_module(f"{paket}.{modul}")


class _Browser:
    """TestClient mit eigenem Thread: Er startet eine eigene Ereignisschleife, und
    im Thread des Tests läuft schon eine."""

    def __init__(self, app, adresse: str = "testclient") -> None:
        from fastapi.testclient import TestClient
        self._client = TestClient(app, client=(adresse, 5000), raise_server_exceptions=False)

    def _ruf(self, methode: str, *args, **kwargs):
        # conftest.py ersetzt get_running_loop; der TestClient hielte die
        # Ersatzschleife für eine laufende und bräche ab.
        echt = mock.patch.object(asyncio, "get_running_loop", asyncio.events.get_running_loop)
        with echt, ThreadPoolExecutor(1) as faden:
            return faden.submit(getattr(self._client, methode), *args, **kwargs).result()

    def get(self, *args, **kwargs):
        return self._ruf("get", *args, **kwargs)

    def post(self, *args, **kwargs):
        return self._ruf("post", *args, **kwargs)


class _Seite(MitEigenerDatenbank):
    """Eine frische Bot-Datenbank, auf die auch die Webseite zeigt."""

    seite = "web"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self._setze(self.modul("config"), DB_PATH=db_modul.DB_PATH)
        self._setze(web_jobs, _schema_ready=False)
        if self.seite == "web":
            with self.modul("database").write_connection() as con:
                self.modul("schema").init_schema(con)

    def modul(self, name: str):
        return _lade(self.seite, name)

    def _setze(self, ziel, **werte) -> None:
        for name, wert in werte.items():
            patcher = mock.patch.object(ziel, name, wert)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def bestand(self) -> dict[str, int]:
        async with db_modul.db_context() as db:
            cursor = await db.execute(
                "SELECT karten_name, anzahl FROM user_karten WHERE user_id = ?", (SPIELER,))
            return {zeile[0]: zeile[1] for zeile in await cursor.fetchall()}


class ServerListe(_Seite):
    async def test_server_ohne_guild_config_fehlt_nicht(self) -> None:
        await self.schreibe("INSERT INTO guild_config (guild_id, beta_enabled) VALUES (1, 1)")
        await self.schreibe("INSERT INTO guild_allowed_channels VALUES (?, 77)", SERVER)
        await self.schreibe("INSERT INTO guild_message_visibility (guild_id, message_key, visibility) "
                            "VALUES (2, 'x', 'public')")
        await self.schreibe("INSERT INTO guild_feature_toggles VALUES ('3', 'y', 1, '')")

        server = {s["guild_id"]: s for s in self.modul("queries").guild_settings()}

        self.assertEqual(set(server), {"1", "2", "3", str(SERVER)})
        self.assertTrue(server["1"]["beta"])
        self.assertEqual(server[str(SERVER)]["erlaubte_kanaele"], ["77"])
        self.assertFalse(server[str(SERVER)]["wartungsmodus"])
        self.assertEqual(server["2"]["sichtbarkeit"], {"x": "public"})
        self.assertEqual(server["3"]["schalter"], {"y": True})
        einzeln = self.modul("queries").guild_settings(str(SERVER))
        self.assertEqual([s["guild_id"] for s in einzeln], [str(SERVER)])


class KartenVarianten(_Seite):
    def buche(self, karte: str, menge: int, *, weg: bool) -> dict:
        return self.modul("actions").adjust_card(
            user_id=SPIELER, card_name=karte, amount=menge, remove=weg)

    async def test_geben_und_wegnehmen_wie_der_bot(self) -> None:
        self.buche("Iron-Man", 2, weg=False)
        self.assertEqual(await self.bestand(), {"Standard_Iron-Man": 2})
        self.assertEqual(self.buche("Iron-Man", 1, weg=True)["gebucht"], 1)
        self.assertEqual(await self.bestand(), {"Standard_Iron-Man": 1})

    async def test_varianten_sind_vergebbar(self) -> None:
        self.buche("alpha_iron-man", 1, weg=False)
        self.buche("Standard_Iron-Man", 1, weg=False)
        self.assertEqual(await self.bestand(), {"Alpha_Iron-Man": 1, "Standard_Iron-Man": 1})

    async def test_alter_falscher_name_bleibt_wegnehmbar(self) -> None:
        await self.schreibe("INSERT INTO user_karten VALUES (?, 'Iron-Man', 2)", SPIELER)
        await self.schreibe("INSERT INTO user_karten VALUES (?, 'Standard_Iron-Man', 1)", SPIELER)
        ergebnis = self.buche("Iron-Man", 2, weg=True)
        self.assertEqual((ergebnis["vorher"], ergebnis["gebucht"]), (3, 2))
        self.assertEqual(await self.bestand(), {"Standard_Iron-Man": 1})
        self.buche("Iron-Man", 1, weg=True)
        self.assertEqual(await self.bestand(), {})

    async def test_andere_karten_unveraendert(self) -> None:
        self.buche("Black Widow", 1, weg=False)
        self.assertEqual(await self.bestand(), {"Black Widow": 1})


class Knopffarben(_Seite):
    async def test_jede_farbe_besteht_die_kartenpruefung(self) -> None:
        editor = self.modul("karteneditor")
        self.assertEqual(set(editor.KNOEPFE), {"red", "blue", "green", "grey"})
        self.assertLessEqual(set(editor.KNOEPFE), set(card_validation.ALLOWED_BUTTON_STYLES))
        karte = next(k for k in editor._rohkarten() if k["name"] == "Black Widow")
        for farbe in editor.KNOEPFE:
            angriffe = [{"button_style": farbe} for _ in karte["attacks"]]
            gespeichert = editor.setze("Black Widow", {"attacks": angriffe})
            self.assertEqual({a["button_style"] for a in gespeichert["attacks"]}, {farbe})

    async def test_jede_karte_laesst_sich_mit_ihren_eigenen_farben_speichern(self) -> None:
        editor = self.modul("karteneditor")
        for karte in editor._rohkarten():
            angriffe = [{"button_style": a["button_style"]} if a.get("button_style") else {}
                        for a in karte["attacks"]]
            with self.subTest(karte["name"]):
                self.assertEqual(editor._pruefe_angriffe(karte["name"], angriffe), karte["attacks"])
        with self.assertRaises(editor.EditorFehler):
            editor._pruefe_angriffe("Black Widow", [{"button_style": "blurple"}, {}, {}, {}])


class SpielerLoeschen(_Seite):
    TABELLEN = {
        "user_karten": "INSERT INTO user_karten VALUES (?, 'Black Widow', 3)",
        "user_units": "INSERT INTO user_units VALUES (?, 50)",
        "user_designs": "INSERT INTO user_designs VALUES (?, 'Black Widow', 2, 'level', 'heute')",
        "user_design_wahl": "INSERT INTO user_design_wahl VALUES (?, 'Black Widow', 2)",
        "belohnungs_protokoll": "INSERT INTO belohnungs_protokoll (user_id, schluessel, art, quelle, am) "
                                "VALUES (?, 'level:5', 'design', 'level', 'heute')",
        "level_rueckfragen": "INSERT INTO level_rueckfragen (guild_id, user_id, von_stufe, auf_stufe, "
                             "erstellt_am) VALUES (1, ?, 5, 0, 'heute')",
        "invite_stats": "INSERT INTO invite_stats VALUES (?, 4)",
    }

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        for sql in self.TABELLEN.values():
            await self.schreibe(sql, SPIELER)

    async def inhalt(self) -> dict:
        return {t: await self.zeile(f"SELECT * FROM {t} WHERE user_id = ?", SPIELER)
                for t in self.TABELLEN}

    async def test_loeschen_und_zurueckholen(self) -> None:
        vorher = await self.inhalt()
        self.assertNotIn(None, vorher.values())
        await self.schreibe("INSERT INTO invite_pending (guild_id, channel_id, inviter_id, invitee_id, "
                            "created_at, status) VALUES (1, 1, ?, 9, 1, 'completed')", SPIELER)
        await self.schreibe("INSERT INTO invite_history (guild_id, channel_id, created_by_id, mode, inviter_id, "
                            "invitee_id, pair_key, created_at, status) "
                            "VALUES (1, 1, 1, 'x', ?, 9, 'p', 1, 'completed')", SPIELER)

        ergebnis = self.modul("actions").delete_player(SPIELER)

        self.assertEqual(set((await self.inhalt()).values()), {None})
        # Ohne diese beiden ließe sich dieselbe Einladung noch einmal belohnen.
        for tabelle in ("invite_pending", "invite_history"):
            self.assertIsNotNone(await self.zeile(f"SELECT * FROM {tabelle}"), tabelle)

        zurueck = self.modul("sicherung").hole_zurueck(ergebnis["papierkorb_id"])
        self.assertEqual(zurueck["fehler"], [])
        self.assertEqual(await self.inhalt(), vorher)

    async def test_ohne_sicherung_wird_nichts_geloescht(self) -> None:
        vorher = await self.inhalt()
        gesperrt = sqlite3.OperationalError("database is locked")
        with mock.patch.object(self.modul("sicherung"), "lege_ab", side_effect=gesperrt):
            with self.assertRaises(sqlite3.OperationalError):
                self.modul("actions").delete_player(SPIELER)
        self.assertEqual(await self.inhalt(), vorher)

    async def test_scheitert_das_loeschen_bleibt_alles_stehen(self) -> None:
        vorher = await self.inhalt()
        await self.schreibe("CREATE TRIGGER stopp BEFORE DELETE ON invite_stats "
                            "BEGIN SELECT RAISE(ABORT, 'geht nicht'); END")
        with self.assertRaises(sqlite3.Error):
            self.modul("actions").delete_player(SPIELER)
        self.assertEqual(await self.inhalt(), vorher)
        self.assertEqual(self.modul("sicherung").liste(), [])

    async def test_der_bot_kann_waehrend_des_loeschens_nichts_dazwischen_buchen(self) -> None:
        """Sonst wäre die Buchung weder in der Sicherung noch in der Datenbank."""
        await db_modul.close_db()
        sicherung = self.modul("sicherung")
        echt, versuche = sicherung.sammle_zeilen, []

        def sammle(*argumente):
            zeilen = echt(*argumente)
            bot = sqlite3.connect(db_modul.DB_PATH, timeout=0)
            try:
                bot.execute("UPDATE user_units SET amount = amount + 1 WHERE user_id = ?", (SPIELER,))
                bot.commit()
                versuche.append("durchgekommen")
            except sqlite3.OperationalError as exc:
                versuche.append(str(exc))
            finally:
                bot.close()
            return zeilen

        with mock.patch.object(sicherung, "sammle_zeilen", side_effect=sammle):
            self.modul("actions").delete_player(SPIELER)
        self.assertEqual(versuche, ["database is locked"])

    async def test_sperre_beim_einsammeln_faellt_auf(self) -> None:
        con = mock.Mock()
        con.execute.side_effect = sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError):
            self.modul("sicherung").sammle_zeilen(con, (("user_karten", "user_id"),), SPIELER)


class AuftraegeAbbrechen(_Seite):
    def neu(self) -> int:
        return self.modul("jobs").create("member.kick", str(SERVER), {}, "Test")["id"]

    async def test_wartender_auftrag_wird_nicht_mehr_ausgefuehrt(self) -> None:
        jobs = self.modul("jobs")
        nummer = self.neu()
        self.assertTrue(jobs.request_cancel(nummer))
        auftrag = jobs.get(nummer)
        self.assertEqual(auftrag["status"], "cancelled")
        self.assertTrue(auftrag["finished_at"])
        self.assertEqual(jobs.active(), [])
        self.assertIsNone(await web_jobs.claim_next())
        self.assertFalse(jobs.request_cancel(nummer))

    async def test_laufender_auftrag_wird_nur_gebeten(self) -> None:
        jobs = self.modul("jobs")
        nummer = self.neu()
        self.assertEqual((await web_jobs.claim_next())["id"], nummer)
        self.assertTrue(jobs.request_cancel(nummer))
        auftrag = jobs.get(nummer)
        self.assertEqual((auftrag["status"], auftrag["finished_at"]), ("running", None))
        self.assertTrue(await web_jobs.is_cancelled(nummer))

    async def test_alte_abbrueche_werden_uebergangen_und_beim_start_beendet(self) -> None:
        """So lagen abgebrochene Aufträge vor dieser Änderung in der Datenbank."""
        alt, neuer = self.neu(), self.neu()
        await self.schreibe("UPDATE web_jobs SET cancel_requested = 1 WHERE id = ?", alt)
        self.assertEqual((await web_jobs.claim_next())["id"], neuer)
        self.assertIsNone(await web_jobs.claim_next())
        await web_jobs.reset_orphaned()
        self.assertEqual(self.modul("jobs").get(alt)["status"], "cancelled")


class NetzbereichePruefen(_Seite):
    async def test_tippfehler_und_falsche_ausfuehrungsart(self) -> None:
        settings = self.modul("settings")
        for aenderung in ({"net.lan": "192.168.68.0/24, 192.168.1.0/99"}, {"net.vpn": "tailscale"},
                          {"exec.mode": "sofort"}):
            with self.subTest(aenderung), self.assertRaisesRegex(ValueError, "nichts gespeichert"):
                settings.set_many(aenderung)
        settings.set_many({"net.lan": "192.168.68.0/24\nfd00::/8", "exec.mode": "direct"})
        self.assertEqual(settings.get_list("net.lan"), ["192.168.68.0/24", "fd00::/8"])


@nur_mit_fastapi
class Zugang(_Seite):
    PASSWORT = "Müller1"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self._setze(self.modul("config"), WEB_PASSWORD=self.PASSWORT, DISCORD_CLIENT_ID=None,
                    DISCORD_CLIENT_SECRET=None, TRUST_PROXY=True)
        self.modul("settings").set_many({"net.lan": "192.168.0.0/16", "net.vpn": "100.64.0.0/10"})

    def browser(self, adresse: str) -> _Browser:
        browser = _Browser(self.modul("main").app, adresse)
        antwort = browser.post("/api/auth/password", json={"password": self.PASSWORT})
        self.assertEqual(antwort.status_code, 200, antwort.text)
        return browser

    def speichere(self, browser, werte: dict, **mehr):
        return browser.post("/api/settings", json={"changes": werte}, **mehr)

    async def test_umlaut_im_passwort(self) -> None:
        browser = self.browser(HEIMNETZ)
        self.assertEqual(browser.post("/api/auth/password", json={"password": "Möller1"}).status_code, 401)
        protokoll = await self.zeile("SELECT action FROM web_audit ORDER BY id DESC")
        self.assertEqual(protokoll["action"], "login.fehlgeschlagen")

    async def test_gefaelschtes_cookie_mit_umlaut_ist_nur_ungueltig(self) -> None:
        """Vorher brach der Vergleich ab, und die Seite antwortete mit einem Serverfehler."""
        auth = self.modul("auth")
        echt = auth._encode({"exp": time.time() + 60})
        self.assertIsNotNone(auth._decode(echt))
        self.assertIsNone(auth._decode(echt.rpartition(".")[0] + ".gefälscht"))

    async def test_vpn_kann_sich_nicht_zum_heimnetz_erklaeren(self) -> None:
        browser = self.browser(VPN)
        settings = self.modul("settings")
        for werte in ({"net.lan": "100.64.0.0/10"}, {"net.vpn": "0.0.0.0/0"}, {"exec.mode": "direct"}):
            with self.subTest(werte):
                antwort = self.speichere(browser, werte)
                self.assertEqual(antwort.status_code, 403)
                self.assertIn("nur aus dem Heimnetz", antwort.json()["detail"])
        self.assertEqual(settings.get("net.lan"), "192.168.0.0/16")
        self.assertEqual(browser.post("/api/actions/player/delete",
                                      json={"user_id": "1"}).status_code, 403)

    async def test_vpn_darf_den_rest_speichern(self) -> None:
        """Die Oberfläche schickt immer alle Felder mit, auch die unveränderten."""
        alle = self.modul("settings").get_all()
        antwort = self.speichere(self.browser(VPN), {**alle, "ui.theme": "light"})
        self.assertEqual(antwort.status_code, 200, antwort.text)
        self.assertEqual(self.modul("settings").get("ui.theme"), "light")

    async def test_niemand_sperrt_sich_selbst_aus(self) -> None:
        browser = self.browser(HEIMNETZ)
        antwort = self.speichere(browser, {"net.lan": "192.168.1.0/24"})
        self.assertEqual(antwort.status_code, 400)
        self.assertIn(HEIMNETZ, antwort.json()["detail"])
        self.assertEqual(self.speichere(browser, {"net.lan": "192.168.68.0/24"}).status_code, 200)
        self.assertEqual(browser.get("/api/settings").status_code, 200)

    async def test_hinter_einem_proxy_zaehlt_die_eigene_adresse(self) -> None:
        browser = self.browser("192.168.1.5")
        kopf = {"X-Forwarded-For": HEIMNETZ}
        antwort = self.speichere(browser, {"net.lan": "192.168.1.0/24"}, headers=kopf)
        self.assertEqual(antwort.status_code, 400)
        self.assertIn(HEIMNETZ, antwort.json()["detail"])

    async def test_vom_server_selbst_kommt_man_immer_hinein(self) -> None:
        with self.modul("database").write_connection() as con:
            con.execute("UPDATE web_settings SET value = '10.9.9.0/24' WHERE key = 'net.lan'")
        browser = self.browser("127.0.0.1")
        self.assertEqual(self.speichere(browser, {"net.lan": "192.168.0.0/16"}).status_code, 200)
        # Ein durchgereichter fremder Besucher wird dadurch nicht zum Heimnetz.
        self.assertEqual(browser.get("/api/settings",
                                     headers={"X-Forwarded-For": "8.8.8.8"}).status_code, 403)

    async def test_grund_mit_umlaut_erreicht_discord(self) -> None:
        import httpx
        from urllib.parse import unquote
        kopf = self.modul("discordapi")._reason("Über Kartenbot Web")
        gesendet = httpx.Request("PUT", "http://test", headers=kopf).headers["X-Audit-Log-Reason"]
        self.assertTrue(gesendet.isascii())
        self.assertEqual(unquote(gesendet), "Über Kartenbot Web")
        lang = self.modul("discordapi")._reason("ü" * 5000)["X-Audit-Log-Reason"]
        self.assertEqual(unquote(lang), "ü" * 400)


class AlteSeite(_Seite):
    seite = "website"
    THREAD = 1412345678901234567
    GERUNDET = 1412345678901234700      # das macht JavaScript daraus

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.schreibe("INSERT INTO managed_threads (thread_id, guild_id, status, updated_at) "
                            "VALUES (?, ?, 'active', 1)", self.THREAD, SERVER)

    async def test_gefaelschtes_cookie_mit_umlaut_ist_nur_ungueltig(self) -> None:
        auth = self.modul("auth")
        echt = auth._sign(int(time.time()) + 60)
        self.assertTrue(auth._verify(echt))
        self.assertFalse(auth._verify(echt.partition(".")[0] + ".gefälscht"))

    async def test_ids_gehen_als_text_raus(self) -> None:
        # Der Weg über JSON, weil dort im Browser gerundet wird.
        daten = json.loads(json.dumps(self.modul("queries").health_stats()))
        thread = daten["managed_threads"][0]
        self.assertEqual((thread["thread_id"], thread["guild_id"]), (str(self.THREAD), str(SERVER)))

    async def test_null_bleibt_eine_zahl(self) -> None:
        self.assertEqual(self.modul("database")._ids_als_text({"active_player_id": 0, "guild_id": None}),
                         {"active_player_id": 0, "guild_id": None})

    async def test_spielerseite_zaehlt_eigene_befehle_weiter(self) -> None:
        await self.schreibe("INSERT INTO analytics_events (created_at, event_type, actor_user_id, "
                            "command_name, payload_json) VALUES (1, 'command_used', ?, 'karten', '{}')", SPIELER)
        seite = self.modul("queries").user_full(SPIELER)
        self.assertEqual(seite["top_commands"], [{"label": "karten", "value": 1}])

    async def test_thread_schliessen_meldet_daneben(self) -> None:
        actions, names = self.modul("actions"), self.modul("names")
        with mock.patch.object(names, "enabled", return_value=True), \
                mock.patch.object(names, "discord_request", return_value=(None, 404)) as discord:
            with self.assertRaisesRegex(actions.DashboardDBError, "nicht gefunden"):
                actions.close_thread(self.GERUNDET, True)
            discord.assert_not_called()
            actions.close_thread(self.THREAD, True)
        self.assertEqual((await self.zeile("SELECT status FROM managed_threads"))["status"], "deleted")

    @nur_mit_fastapi
    async def test_umlaut_im_passwort(self) -> None:
        self._setze(self.modul("config"), DASHBOARD_PASSWORD="Müller1")
        browser = _Browser(self.modul("main").app)
        for passwort, erwartet in (("Müller1", 200), ("Möller1", 401), ("Muller1", 401)):
            with self.subTest(passwort):
                antwort = browser.post("/api/admin/login", json={"password": passwort})
                self.assertEqual(antwort.status_code, erwartet)


class DockerAbbild(unittest.TestCase):
    """Das Abbild enthält nur, was im Dockerfile steht — sonst fehlt dem Backend
    im Container ein Bot-Modul, obwohl hier alles läuft."""

    @staticmethod
    def kopien() -> list[tuple[list[str], str]]:
        text = (ROOT / "web" / "Dockerfile").read_text(encoding="utf-8")
        zeilen = re.sub(r"\\\s*\n", " ", text).splitlines()
        teile = [zeile.split()[1:] for zeile in zeilen if zeile.startswith("COPY ")]
        return [(quellen, ziel) for *quellen, ziel in teile]

    @staticmethod
    def bot_module() -> set[str]:
        """Alles, was web/app aus dem Bot-Ordner importiert, auch innerhalb von Funktionen."""
        def gibt_es(name: str) -> bool:
            pfad = ROOT.joinpath(*name.split("."))
            return pfad.with_suffix(".py").is_file() or (pfad / "__init__.py").is_file()

        gefunden = set()
        for datei in (ROOT / "web" / "app").glob("*.py"):
            for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
                if isinstance(knoten, ast.Import):
                    namen = [a.name for a in knoten.names]
                elif isinstance(knoten, ast.ImportFrom) and not knoten.level:
                    namen = [knoten.module] + [f"{knoten.module}.{a.name}" for a in knoten.names]
                else:
                    continue
                gefunden.update(name for name in namen if gibt_es(name))
        return gefunden

    def test_alle_bot_module_sind_im_abbild_importierbar(self) -> None:
        module = sorted(self.bot_module())
        self.assertLessEqual({"karten", "mission_enemies", "services.card_testrun", "services.lernen",
                              "services.card_variants", "services.card_validation"}, set(module))
        with tempfile.TemporaryDirectory(prefix="kartenbot-abbild-",
                                         ignore_cleanup_errors=True) as ordner:
            for quellen, ziel in self.kopien():
                for quelle in quellen:
                    von = ROOT / quelle
                    nach = Path(ordner) / ziel.lstrip("/")
                    if von.is_dir():
                        shutil.copytree(von, nach, dirs_exist_ok=True,
                                        ignore=shutil.ignore_patterns("__pycache__", "missionen"))
                        continue
                    if ziel.endswith("/"):
                        nach = nach / von.name
                    nach.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(von, nach)
            # -S lässt alle installierten Pakete weg: discord.py und aiosqlite gibt
            # es im Container auch nicht.
            befehl = ("import importlib, sys\nsys.path.insert(0, sys.argv[1])\n"
                      "for name in sys.argv[2:]:\n"
                      "    try: importlib.import_module(name)\n"
                      "    except Exception as exc: print(f'{name}: {exc!r}')\n")
            lauf = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", befehl, str(Path(ordner) / "app"), *module],
                capture_output=True, text=True, timeout=60)
        self.assertEqual((lauf.stdout.strip(), lauf.stderr.strip(), lauf.returncode), ("", "", 0))

    def test_jede_kopierte_datei_loest_einen_neuen_bau_aus(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "web-image.yml").read_text(encoding="utf-8")
        ausloeser = set(re.findall(r"^\s+- '([^']+)'", workflow, re.M))
        for quellen, _ in self.kopien():
            for quelle in quellen:
                abgedeckt = {quelle, f"{quelle}/**", f"{quelle.split('/')[0]}/**"}
                self.assertTrue(abgedeckt & ausloeser, f"{quelle} fehlt in web-image.yml")


class DockerCompose(unittest.TestCase):
    def test_beide_seiten_binden_den_ganzen_ordner_ein(self) -> None:
        """SQLite legt -wal und -shm neben der Datenbank an und löscht sie wieder."""
        for seite in ("web", "website"):
            text = (ROOT / seite / "docker-compose.yml").read_text(encoding="utf-8")
            eingebunden = re.findall(r"^\s+- (\S+:/data\S*)", text, re.M)
            self.assertEqual(eingebunden, ["${KARTENBOT_DIR:-..}:/data"], seite)


if __name__ == "__main__":
    unittest.main()
