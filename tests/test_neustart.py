"""Was nach einem Neustart oder einer Discord-Störung noch da sein muss."""
from __future__ import annotations

import asyncio
import io
import sqlite3
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot
from services import afk_tracker, db as db_modul, role_manager, runtime_store
from services.user_data import add_units, get_units
from tests.db_hilfe import MitEigenerDatenbank

SPIELER, GEGNER = 111, 222
SERVER, KANAL = 1, 500


def _klick(user_id: int = SPIELER) -> MagicMock:
    it = MagicMock(name="interaction")
    it.user.id = user_id
    it.message.edit = AsyncMock()
    for name in ("send_message", "defer", "edit_message"):
        setattr(it.response, name, AsyncMock())
    it.followup.send = AsyncMock()
    return it


class KnoepfeNachNeustartTests(MitEigenerDatenbank):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        bot._restored_message_ids.clear()
        self.addCleanup(bot._restored_message_ids.clear)
        self.angemeldet: dict[int, discord.ui.View] = {}
        self.kanal = AsyncMock(return_value=SimpleNamespace(id=KANAL))
        self.nachricht = AsyncMock(side_effect=lambda _kanal, nummer: SimpleNamespace(id=nummer, guild=None))
        for ziel, ersatz in (
            ("bot._fetch_channel_or_none", self.kanal),
            ("bot._fetch_message_or_none", self.nachricht),
        ):
            p = patch(ziel, new=ersatz)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(bot.bot, "add_view", new=lambda view, *, message_id: self.angemeldet.update({message_id: view}))
        p.start()
        self.addCleanup(p.stop)

    async def _merke(self, nummer: int, view, *, kanal: int = KANAL) -> None:
        await runtime_store.upsert_durable_view(
            guild_id=SERVER, channel_id=kanal, message_id=nummer, view_kind=view.durable_view_kind,
            payload=view.durable_payload(), exclusive=view.durable_exclusive,
        )

    async def _gemerkt(self) -> list[int]:
        return sorted(int(z["message_id"]) for z in await runtime_store.list_durable_views())

    async def test_stoerung_loescht_keine_knoepfe(self) -> None:
        """Bis v2.5.0 galt „Discord antwortet nicht“ als „Nachricht gelöscht“, und der Kampf war tot."""
        await self._merke(10, bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"]))
        self.kanal.side_effect = bot.DiscordUnavailable("503")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(await bot._restore_durable_views(), 1)
        self.assertEqual((await self._gemerkt(), self.angemeldet), ([10], {}))

        self.kanal.side_effect = None
        self.assertEqual(await bot._restore_durable_views(), 0)
        self.assertIsInstance(self.angemeldet[10], bot.MissionStartCardSelectView)

    async def test_geloeschte_nachricht_wird_vergessen(self) -> None:
        await self._merke(10, bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"]))
        self.nachricht.side_effect = None
        self.nachricht.return_value = None
        self.assertEqual(await bot._restore_durable_views(), 0)
        self.assertEqual((await self._gemerkt(), self.angemeldet), ([], {}))

    async def test_neuverbindung_ersetzt_keine_laufende_ansicht(self) -> None:
        await self._merke(10, bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"]))
        await bot._restore_durable_views()
        erste = self.angemeldet[10]
        await bot._restore_durable_views()
        self.assertIs(self.angemeldet[10], erste)

    async def test_andere_karte_funktioniert_auch_nach_dem_neustart(self) -> None:
        """Der Neustart muss die Style-Auswahl wiederfinden, nicht die Heldenliste davor."""
        view = bot.MissionStartCardSelectView(
            SPIELER, {"waves": 1}, is_admin=False, user_karten=["Alpha_Iron-Man", "Standard_Iron-Man"]
        )
        view.select._values = ["Iron-Man"]
        klick = _klick()
        klick.message.id = 10
        klick.message.channel.id = KANAL
        klick.message.channel.guild = MagicMock(spec=discord.Guild)
        klick.message.channel.guild.id = SERVER
        await view.select_callback(klick)
        await bot._restore_durable_views()
        kennungen = {getattr(teil, "custom_id", None) for teil in self.angemeldet[10].children}
        self.assertIn("mission_card_select:back", kennungen)

    async def test_mehrere_einladungen_im_selben_kanal_ueberleben(self) -> None:
        """Vorher merkte sich der Bot je Kanal nur eine Nachricht, ältere Einladungen waren nach dem Neustart tot."""
        for nummer in (10, 11, 12):
            await self._merke(nummer, bot.InviteConfirmationView(nummer, need_admin_gate=False))
        self.assertEqual(await self._gemerkt(), [10, 11, 12])

    async def test_im_kampf_thread_zaehlt_nur_die_neueste_nachricht(self) -> None:
        view = bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"])
        await self._merke(10, view)
        await self._merke(11, view)
        await self._merke(12, view, kanal=KANAL + 1)
        self.assertEqual(await self._gemerkt(), [11, 12])

    async def test_ein_fehler_haelt_die_uebrigen_nicht_auf(self) -> None:
        view = bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"])
        await self._merke(10, view)
        await self._merke(11, view, kanal=KANAL + 1)
        echt = bot._restore_durable_view_instance

        async def einmal_kaputt(**kwargs):
            if not self.angemeldet and not hasattr(self, "_schon"):
                self._schon = True
                raise ValueError("kaputte Zeile")
            return await echt(**kwargs)

        with patch("bot._restore_durable_view_instance", new=einmal_kaputt), self.assertLogs(level="ERROR"):
            await bot._restore_durable_views()
        self.assertEqual(len(self.angemeldet), 1)

    async def test_wiederholt_bis_discord_wieder_antwortet(self) -> None:
        pausen: list[float] = []

        async def schlaf(sekunden):
            pausen.append(sekunden)

        with patch("bot.asyncio.sleep", new=schlaf), patch(
            "bot._restore_durable_views", AsyncMock(side_effect=[2, 1, 0])
        ), patch("bot.resend_pending_requests", AsyncMock(return_value=0)), self.assertLogs(level="WARNING"):
            await bot._restore_after_restart()
        self.assertEqual(pausen, [0, 30, 120])

    async def test_neuer_kampf_waehrend_der_wiederholungen_bleibt_unberuehrt(self) -> None:
        """Er hat seine Ansicht schon. Eine zweite würde ihn auf den gespeicherten Stand zurücksetzen."""
        view = bot.MissionStartCardSelectView(SPIELER, {"waves": 1}, is_admin=False, user_karten=["Hulk"])
        await self._merke(10, view)
        self.kanal.side_effect = bot.DiscordUnavailable("503")

        async def schlaf(sekunden):
            if sekunden == 30:  # Discord ist wieder da, und jemand hat inzwischen neu angefangen.
                await self._merke(11, view, kanal=KANAL + 1)
                self.kanal.side_effect = None

        with patch("bot.asyncio.sleep", new=schlaf), self.assertLogs(level="WARNING"):
            await bot._restore_after_restart()
        self.assertEqual(sorted(self.angemeldet), [10])
        self.assertEqual(await self._gemerkt(), [10, 11])


class DiscordAntwortTests(unittest.IsolatedAsyncioTestCase):
    """„Gibt es nicht mehr“ und „antwortet gerade nicht“ sind zwei verschiedene Dinge."""

    @staticmethod
    def _fehler(art, status: int):
        return art(MagicMock(status=status, reason=""), "")

    async def test_kanal_und_nachricht(self) -> None:
        dauerhaft = (self._fehler(discord.NotFound, 404), self._fehler(discord.Forbidden, 403))
        voruebergehend = (
            self._fehler(discord.HTTPException, 503), self._fehler(discord.DiscordServerError, 500),
            asyncio.TimeoutError(), ConnectionResetError(),
        )
        kanal = MagicMock()
        wege = (
            (lambda: bot._fetch_channel_or_none(KANAL), patch.object(bot.bot, "fetch_channel", new_callable=AsyncMock)),
            (lambda: bot._fetch_message_or_none(kanal, 10), patch.object(kanal, "fetch_message", new_callable=AsyncMock)),
        )
        for hole, ersatz in wege:
            with ersatz as abruf:
                for fehler in dauerhaft:
                    abruf.side_effect = fehler
                    with self.subTest(fehler=repr(fehler)):
                        self.assertIsNone(await hole())
                for fehler in voruebergehend:
                    abruf.side_effect = fehler
                    with self.subTest(fehler=repr(fehler)), self.assertRaises(bot.DiscordUnavailable):
                        await hole()


class WiederbelebenTests(MitEigenerDatenbank):
    STAND = {"mission_data": {"waves": 4}, "next_wave": 4, "total_waves": 4, "selected_card_name": "Hulk"}

    async def _view(self) -> bot.MissionBossReviveView:
        """So, wie sie nach einem Neustart aus der Datenbank kommt."""
        alt = bot.MissionBossReviveView(SPIELER, self.STAND, cost=1, mode="restart_boss")
        self.assertIsNone(alt.timeout, "nach 5 Minuten waren die Knöpfe früher tot")
        neu = await bot._restore_durable_view_instance(
            guild_id=SERVER, channel=None, view_kind=alt.durable_view_kind, payload=alt.durable_payload()
        )
        self.assertEqual(neu.durable_payload(), alt.durable_payload())
        return neu

    async def test_ohne_unit_passiert_nichts(self) -> None:
        view, klick = await self._view(), _klick()
        await view.revive(klick)
        self.assertIn("Du brauchst", klick.response.send_message.await_args.args[0])
        self.assertFalse(view.is_finished())

    async def test_bei_einer_stoerung_ist_nichts_verloren(self) -> None:
        """Der echte Start, nur Discord nimmt die Kampf-Nachricht nicht an."""
        await add_units(SPIELER, 1)
        view = await self._view()
        view.mission_state["mission_data"] = bot.build_mission_from_operation("operation_hexenfeuer", mission_number=1)
        klick = _klick()
        with patch("bot.asyncio.sleep", AsyncMock()), patch("bot._safe_send_channel", AsyncMock(return_value=None)):
            await view.revive(klick)
        self.assertEqual(await get_units(SPIELER), 1)
        self.assertFalse(view.is_finished())
        klick.message.edit.assert_not_awaited()

        with patch("bot._safe_send_channel", AsyncMock()) as senden:
            await view.revive(klick)
        self.assertIsInstance(senden.await_args.kwargs["view"], bot.MissionBattleView)
        self.assertEqual(await get_units(SPIELER), 0)
        self.assertTrue(view.is_finished())
        klick.message.edit.assert_awaited_once_with(view=None)


class LaufenderKampfTests(MitEigenerDatenbank):
    async def _sitzung(self) -> int:
        return await runtime_store.save_active_session(
            session_id=None, kind="fight", guild_id=SERVER, channel_id=KANAL, thread_id=KANAL,
            battle_message_id=1, log_message_id=2, status="active", payload={"player1_hp": 100, "round_counter": 3},
        )

    async def test_notiz_ueberschreibt_den_spielstand_nicht(self) -> None:
        nummer = await self._sitzung()
        self.assertTrue(await runtime_store.patch_active_session_payload(nummer, {"ui_needs_resend": True}))
        stand = (await runtime_store.get_active_session(nummer))["payload"]
        self.assertEqual(stand, {"player1_hp": 100, "round_counter": 3, "ui_needs_resend": True})

    async def test_beendeter_kampf_wird_nicht_wieder_aktiv(self) -> None:
        nummer = await self._sitzung()
        await runtime_store.update_session_status(nummer, "completed")
        self.assertFalse(await runtime_store.patch_active_session_payload(nummer, {"ui_needs_resend": True}))
        self.assertEqual((await runtime_store.get_active_session(nummer))["status"], "completed")

    async def test_auf_der_website_aufgeraeumt_und_trotzdem_weitergespielt(self) -> None:
        """Live-Betrieb löscht Sitzungen, die einen Tag stillstehen, auch pausierte Missionen."""
        nummer, andere = await self._sitzung(), await self._sitzung()
        await self.schreibe("DELETE FROM active_sessions WHERE session_id = ?", nummer)
        gleiche = await runtime_store.save_active_session(
            session_id=nummer, kind="mission", guild_id=SERVER, channel_id=KANAL, thread_id=KANAL,
            battle_message_id=1, log_message_id=2, status="active", payload={"player_hp": 60},
        )
        self.assertEqual(gleiche, nummer)
        stand = await runtime_store.get_active_session(nummer)
        self.assertEqual((stand["kind"], stand["status"], stand["payload"]), ("mission", "active", {"player_hp": 60}))
        self.assertEqual((await runtime_store.get_active_session(andere))["payload"]["player1_hp"], 100)


class ErinnerungTests(MitEigenerDatenbank):
    async def _kampf(self) -> afk_tracker.AfkState:
        stand = await afk_tracker.create_battle_state("battle:500", KANAL, SPIELER, GEGNER, SPIELER, now=0)
        stand.round_number = 5
        await afk_tracker.persist(stand)
        return stand

    async def test_nach_langer_auszeit_nur_eine_nachricht(self) -> None:
        stand = await self._kampf()
        with patch.object(afk_tracker, "_send_ping", AsyncMock(return_value=False)) as senden:
            await afk_tracker.tick(MagicMock(), stand, now=8 * 3600)
            await afk_tracker.tick(MagicMock(), await afk_tracker.load_state("battle:500"), now=8 * 3600 + 300)
        self.assertEqual(senden.await_count, 1)

    async def test_zug_waehrend_der_erinnerung_bleibt_erhalten(self) -> None:
        stand = await self._kampf()

        async def senden(*_args):
            await afk_tracker.touch_battle_turn("battle:500", SPIELER, now=8 * 3600)
            return False

        with patch.object(afk_tracker, "_send_ping", new=senden):
            await afk_tracker.tick(MagicMock(), stand, now=8 * 3600)
        neu = await afk_tracker.load_state("battle:500")
        self.assertEqual((neu.active_player_id, neu.round_number, neu.pings_sent_mask), (GEGNER, 6, 0))

    async def test_beendeter_kampf_bekommt_seine_erinnerung_nicht_zurueck(self) -> None:
        stand = await self._kampf()

        async def senden(*_args):
            await afk_tracker.delete_state("battle:500")
            return False

        with patch.object(afk_tracker, "_send_ping", new=senden):
            await afk_tracker.tick(MagicMock(), stand, now=8 * 3600)
        self.assertIsNone(await afk_tracker.load_state("battle:500"))


class RolleAufZeitTests(unittest.IsolatedAsyncioTestCase):
    EINTRAG = {"id": 1, "guild_id": str(SERVER), "user_id": "5", "role_id": "9"}

    async def _entferne(self, **ergebnis) -> bool:
        voll = {"gesetzt": [], "schon_vorhanden": [], "nicht_erlaubt": [], "fehlgeschlagen": [], **ergebnis}
        with patch.object(bot.bot, "get_guild", return_value=MagicMock()), patch.object(
            role_manager, "apply_changes", AsyncMock(return_value=voll)
        ):
            return await bot._remove_expired_role(self.EINTRAG)

    async def test_nur_erledigtes_wird_abgehakt(self) -> None:
        """Vorher galt die Rolle auch dann als entfernt, wenn Discord abgelehnt hatte: Sie blieb für immer."""
        self.assertTrue(await self._entferne(gesetzt=[{}]))
        self.assertTrue(await self._entferne(schon_vorhanden=[{}]))
        self.assertTrue(await self._entferne(nicht_erlaubt=[{"entfallen": True}]))
        self.assertFalse(await self._entferne(nicht_erlaubt=[{"grund": "Rolle steht zu hoch"}]))
        self.assertFalse(await self._entferne(fehlgeschlagen=[{"grund": "500"}]))

    async def test_server_gerade_nicht_erreichbar(self) -> None:
        with patch.object(bot.bot, "get_guild", return_value=None):
            self.assertFalse(await bot._remove_expired_role(self.EINTRAG))


class SicherungTests(MitEigenerDatenbank):
    async def test_backup_enthaelt_auch_die_letzten_buchungen(self) -> None:
        """Neues steht zuerst nur in der WAL-Datei, und die fehlte im verschickten Backup."""
        await add_units(SPIELER, 7)
        self.assertGreater(Path(db_modul.DB_PATH + "-wal").stat().st_size, 0)
        daten = await asyncio.to_thread(bot._zip_database, Path(db_modul.DB_PATH))
        with zipfile.ZipFile(io.BytesIO(daten)) as archiv:
            self.assertEqual(archiv.namelist(), ["kartenbot.db"])
            kopie = Path(self._ordner.name) / "kopie.db"
            kopie.write_bytes(archiv.read("kartenbot.db"))
        verbindung = sqlite3.connect(kopie)
        try:
            self.assertEqual(verbindung.execute("SELECT amount FROM user_units").fetchall(), [(7,)])
            self.assertEqual(verbindung.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        finally:
            verbindung.close()


if __name__ == "__main__":
    unittest.main()
