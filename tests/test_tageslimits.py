"""Tagesbelohnung, Missionslimit und Einladung teilen sich eine Datenbankzeile.

Bis v2.5.0 schrieb jede der drei Funktionen mit ``INSERT OR REPLACE`` die ganze
Zeile neu und löschte damit die Werte der anderen: Wer nach ``/täglich`` eine
Mission startete, konnte ``/täglich`` sofort noch einmal benutzen, und
``/täglich`` setzte umgekehrt den Missionszähler auf 0.
"""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import bot
import game_ui_texts
from services import invite_store, user_data
from tests.db_hilfe import MitEigenerDatenbank

SPIELER = 999_002_001
JETZT = 1_800_000_000
TAG = 24 * 60 * 60


class TaeglicheBelohnungTests(MitEigenerDatenbank):
    async def test_zweiter_versuch_nennt_die_restzeit(self) -> None:
        self.assertEqual(await user_data.claim_daily_reward(SPIELER, JETZT), 0)
        self.assertEqual(await user_data.claim_daily_reward(SPIELER, JETZT + 100), TAG - 100)
        self.assertEqual(await user_data.claim_daily_reward(SPIELER, JETZT + TAG - 1), 1)
        self.assertEqual(await user_data.claim_daily_reward(SPIELER, JETZT + TAG), 0)

    async def test_gleichzeitige_klicks_zahlen_nur_einmal(self) -> None:
        ergebnisse = await asyncio.gather(
            *(user_data.claim_daily_reward(SPIELER, JETZT) for _ in range(20))
        )
        self.assertEqual(ergebnisse.count(0), 1)

    async def test_admins_duerfen_immer(self) -> None:
        for _ in range(3):
            self.assertEqual(await user_data.claim_daily_reward(SPIELER, JETZT, ignore_cooldown=True), 0)

    async def test_mission_gibt_die_belohnung_nicht_wieder_frei(self) -> None:
        await user_data.claim_daily_reward(SPIELER, JETZT)
        await user_data.get_mission_count(SPIELER)
        self.assertTrue(await user_data.claim_mission_slot(SPIELER))
        self.assertGreater(await user_data.claim_daily_reward(SPIELER, JETZT + 60), 0)

    async def test_restzeit_im_text_ist_ein_zeitstempel(self) -> None:
        text = game_ui_texts.TAEGLICH_ZU_FRUEH.format(zeit=JETZT)
        self.assertIn(f"<t:{JETZT}:R>", text)


class MissionslimitTests(MitEigenerDatenbank):
    async def test_nur_so_viele_wie_erlaubt(self) -> None:
        ergebnisse = await asyncio.gather(*(user_data.claim_mission_slot(SPIELER) for _ in range(10)))
        self.assertEqual(ergebnisse.count(True), user_data.MISSIONEN_PRO_TAG)
        self.assertEqual(await user_data.get_mission_count(SPIELER), user_data.MISSIONEN_PRO_TAG)

    async def test_taegliche_belohnung_setzt_den_zaehler_nicht_zurueck(self) -> None:
        self.assertTrue(await user_data.claim_mission_slot(SPIELER))
        await user_data.claim_daily_reward(SPIELER, JETZT)
        self.assertEqual(await user_data.get_mission_count(SPIELER), 1)

    async def test_am_naechsten_tag_geht_es_wieder(self) -> None:
        for _ in range(user_data.MISSIONEN_PRO_TAG):
            self.assertTrue(await user_data.claim_mission_slot(SPIELER))
        self.assertFalse(await user_data.claim_mission_slot(SPIELER))
        morgen = user_data._berlin_midnight_epoch() + TAG
        with patch.object(user_data, "_berlin_midnight_epoch", return_value=morgen):
            self.assertEqual(await user_data.get_mission_count(SPIELER), 0)
            self.assertTrue(await user_data.claim_mission_slot(SPIELER))
            self.assertEqual(await user_data.get_mission_count(SPIELER), 1)

    async def test_zaehler_lesen_schreibt_nichts(self) -> None:
        self.assertEqual(await user_data.get_mission_count(SPIELER), 0)
        self.assertIsNone(await self.zeile("SELECT * FROM user_daily WHERE user_id = ?", SPIELER))


class EinladungTests(MitEigenerDatenbank):
    async def test_einladung_laesst_die_anderen_werte_stehen(self) -> None:
        einlader = SPIELER + 1
        await user_data.claim_daily_reward(SPIELER, JETZT)
        await user_data.claim_mission_slot(SPIELER)
        await self.schreibe(
            "INSERT INTO invite_pending (inviter_id, invitee_id, guild_id, channel_id, created_at, status,"
            " inviter_ok, invitee_ok, need_admin, admin_ok)"
            " VALUES (?, ?, 1, 1, ?, 'pending', 1, 1, 0, 0)",
            einlader, SPIELER, JETZT,
        )
        offen = await self.zeile("SELECT id FROM invite_pending WHERE invitee_id = ?", SPIELER)
        self.assertIsNotNone(await invite_store.finalize_invite_pending_if_ready(offen["id"], alpha_enabled=False))

        zeile = await self.zeile("SELECT * FROM user_daily WHERE user_id = ?", SPIELER)
        self.assertEqual(zeile["used_invite"], 1)
        self.assertEqual(zeile["last_daily"], JETZT)
        self.assertEqual(zeile["mission_count"], 1)


class MissionStartTests(MitEigenerDatenbank):
    """Das Limit greift beim Start, nicht nur beim Öffnen von ``/mission``."""

    def _stand(self, **mehr) -> dict:
        mission = bot.build_mission_from_operation("operation_hexenfeuer", mission_number=1, is_admin=False)
        return {
            "mission_data": mission, "is_admin": False, "selected_card_name": "Black Widow",
            "next_wave": 1, "total_waves": 4, **mehr,
        }

    async def _starte(self, stand: dict):
        interaktion = MagicMock(name="interaction")
        interaktion.user = SimpleNamespace(id=SPIELER, mention="@spieler")
        gesendet = AsyncMock(return_value=object())
        with patch.object(bot, "_safe_send_channel", gesendet):
            ergebnis = await bot._start_mission_wave_in_thread(interaktion, mission_state=stand)
        return ergebnis, gesendet

    async def test_dritte_mission_startet_nicht_und_bleibt_offen(self) -> None:
        for _ in range(user_data.MISSIONEN_PRO_TAG):
            kampf, _ = await self._starte(self._stand())
            self.assertIsInstance(kampf, bot.MissionBattleView)

        kampf, gesendet = await self._starte(self._stand())
        self.assertIsNone(kampf)
        gesendet.assert_awaited_once()
        self.assertIn("pro Tag nicht", gesendet.await_args.kwargs["content"])
        knopf = gesendet.await_args.kwargs["view"]
        self.assertIsInstance(knopf, bot.MissionEncounterPreviewView)
        self.assertFalse(knopf.mission_state.get("mission_counted"))

    async def test_admins_und_laufende_missionen_zaehlen_nicht(self) -> None:
        for stand in (self._stand(is_admin=True), self._stand(mission_counted=True), self._stand(next_wave=2)):
            kampf, _ = await self._starte(stand)
            self.assertIsInstance(kampf, bot.MissionBattleView)
        self.assertEqual(await user_data.get_mission_count(SPIELER), 0)


if __name__ == "__main__":
    unittest.main()
