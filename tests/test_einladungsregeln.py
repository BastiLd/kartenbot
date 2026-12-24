"""Einladungen lassen sich nicht mehrfach abrechnen und bleiben nicht hängen.

Bis v2.5.0 konnte dieselbe Person nacheinander von beliebig vielen Mitgliedern
„eingeladen“ werden, die Admin-Freigabe ließ sich mit vielen gleichzeitig offenen
Einladungen umgehen, und wer die Bestätigungs-Nachricht löschte, sperrte das Paar
für immer.
"""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import bot
import game_ui_texts
from botcommands import level_player
from services import invite_store
from services.user_data import get_infinitydust
from tests.db_hilfe import MitEigenerDatenbank

SERVER = 4711
EINLADER = 100
NEUER = 200


async def _offen(inviter: int = EINLADER, invitee: int = NEUER, *, need_admin: bool = False, server: int = SERVER) -> int:
    nummer, _neu = await invite_store.create_invite_pending(
        guild_id=server, channel_id=1, created_by_id=inviter, mode="inviter", inviter_id=inviter,
        invitee_id=invitee, invitee_is_admin=False, need_admin=need_admin,
    )
    return nummer


async def _bestaetige(nummer: int, *, admin: bool = False) -> dict | None:
    await invite_store.mark_invite_pending_flag(nummer, inviter=True)
    await invite_store.mark_invite_pending_flag(nummer, invitee=True, admin=admin)
    return await invite_store.finalize_invite_pending_if_ready(nummer, alpha_enabled=False)


class AbrechnungTests(MitEigenerDatenbank):
    async def test_jede_person_zaehlt_je_server_nur_einmal(self) -> None:
        erste = await _offen(inviter=1)
        zweite = await _offen(inviter=2)  # beide offen, bevor eine abgeschlossen ist
        self.assertIn("reward_summary", await _bestaetige(erste))
        self.assertEqual(await _bestaetige(zweite), {"blocked": "already_invited"})
        self.assertEqual(await invite_store.get_invite_completed_count(2), 0)
        self.assertEqual(await get_infinitydust(NEUER), 5)
        self.assertTrue(await invite_store.was_already_invited(SERVER, NEUER))
        self.assertFalse(await invite_store.was_already_invited(SERVER + 1, NEUER))

    async def test_viele_offene_einladungen_umgehen_die_freigabe_nicht(self) -> None:
        nummern = [await _offen(invitee=NEUER + i) for i in range(8)]  # alle noch ohne Freigabe angelegt
        ergebnisse = [await _bestaetige(nummer) for nummer in nummern]
        self.assertEqual(sum(1 for e in ergebnisse if "reward_summary" in e), invite_store.ADMIN_APPROVAL_FROM)
        self.assertEqual(ergebnisse[-1], {"blocked": "needs_admin"})
        self.assertEqual((await invite_store.load_invite_pending(nummern[-1]))["need_admin"], 1)
        self.assertIn("reward_summary", await _bestaetige(nummern[-1], admin=True))

    async def test_gleichzeitige_haekchen_gehen_nicht_verloren(self) -> None:
        nummer = await _offen()
        await asyncio.gather(
            invite_store.mark_invite_pending_flag(nummer, inviter=True),
            invite_store.mark_invite_pending_flag(nummer, invitee=True),
        )
        zeile = await invite_store.load_invite_pending(nummer)
        self.assertEqual((zeile["inviter_ok"], zeile["invitee_ok"], zeile["admin_ok"]), (1, 1, 0))

    async def test_gleichzeitiger_abschluss_zahlt_einmal(self) -> None:
        nummer = await _offen()
        await invite_store.mark_invite_pending_flag(nummer, inviter=True, invitee=True)
        ergebnisse = await asyncio.gather(*(
            invite_store.finalize_invite_pending_if_ready(nummer, alpha_enabled=False) for _ in range(5)
        ))
        self.assertEqual(sum(1 for e in ergebnisse if e and "reward_summary" in e), 1)
        self.assertEqual(await get_infinitydust(NEUER), 5)


class AuswahlTests(MitEigenerDatenbank):
    """Der Weg über das Menü von /eingeladen."""

    def _server(self) -> MagicMock:
        guild = MagicMock(name="guild")
        guild.id = SERVER
        beigetreten = datetime.now(timezone.utc) - timedelta(hours=2)
        guild.get_member = lambda uid: SimpleNamespace(id=uid, joined_at=beigetreten, roles=[], mention=f"<@{uid}>")
        self.alte_nachricht = MagicMock(name="alte Nachricht")
        self.alte_nachricht.delete = AsyncMock()
        guild.get_channel_or_thread.return_value.get_partial_message.return_value = self.alte_nachricht
        return guild

    async def _waehle(self, person: int = NEUER, *, ist_bot: bool = False, gesendet: bool = True):
        view = bot.InviteUserSelectView(EINLADER, "inviter")
        self.addCleanup(view.stop)
        auswahl = view.children[0]
        auswahl._values = [SimpleNamespace(id=person, bot=ist_bot)]
        interaction = MagicMock(name="interaction")
        interaction.user.id = EINLADER
        interaction.guild = self._server()
        interaction.channel.id = 1
        interaction.response.is_done = lambda: False
        interaction.response.send_message = AsyncMock()
        interaction.response.edit_message = AsyncMock()
        gepostet: list[dict] = []

        async def sende(_interaction, _kanal, **kwargs):
            gepostet.append(kwargs)
            return SimpleNamespace(id=9000 + len(gepostet)) if gesendet else None

        with patch("bot._safe_send_channel", new=sende):
            await auswahl.callback(interaction)
        for eintrag in gepostet:
            eintrag["view"].stop()
        return interaction, gepostet

    def _antwort(self, interaction) -> str:
        aufruf = interaction.response.send_message.await_args
        return str(aufruf.args[0] if aufruf.args else aufruf.kwargs.get("content"))

    async def test_menue_ist_die_mitgliedersuche_von_discord(self) -> None:
        """Das alte Menü zeigte höchstens 25 Leute, neue Mitglieder fehlten oft."""
        view = bot.InviteUserSelectView(EINLADER, "invitee")
        self.addCleanup(view.stop)
        self.assertIsInstance(view.children[0], bot.ui.UserSelect)

    async def test_offene_einladung_wird_neu_gepostet_statt_blockiert(self) -> None:
        _i, erste = await self._waehle()
        zeile = await invite_store.find_existing_invite_pair(SERVER, EINLADER, NEUER)
        await invite_store.mark_invite_pending_flag(zeile["id"], inviter=True)
        _i, zweite = await self._waehle()
        self.assertEqual((len(erste), len(zweite)), (1, 1))
        self.alte_nachricht.delete.assert_awaited_once()
        self.assertEqual(zweite[0]["view"].pending_id, zeile["id"])
        # Wer schon zugestimmt hatte, muss es nicht noch einmal tun.
        self.assertIn(game_ui_texts.INVITE_CONFIRM_ACK_INVITER, zweite[0]["embed"].description)
        self.assertEqual((await invite_store.load_invite_pending(zeile["id"]))["message_id"], 9001)

    async def test_nicht_gepostet_heisst_nicht_blockiert(self) -> None:
        interaction, _posts = await self._waehle(gesendet=False)
        self.assertIn("konnte hier nicht gepostet werden", self._antwort(interaction))
        self.assertIsNone(await invite_store.find_existing_invite_pair(SERVER, EINLADER, NEUER))
        _interaction, posts = await self._waehle()
        self.assertEqual(len(posts), 1)

    async def test_schon_gezaehlte_person_und_bots_werden_abgelehnt(self) -> None:
        await _bestaetige(await _offen(inviter=EINLADER + 1))
        interaction, posts = await self._waehle()
        self.assertEqual((posts, self._antwort(interaction)), ([], game_ui_texts.INVITE_ALREADY_COUNTED))
        interaction, posts = await self._waehle(NEUER + 1, ist_bot=True)
        self.assertEqual(posts, [])
        self.assertIn("Bots", self._antwort(interaction))


class KnopfTests(MitEigenerDatenbank):
    async def test_admin_knopf_erscheint_wenn_die_schwelle_erst_jetzt_erreicht_ist(self) -> None:
        nummer = await _offen()
        await self.schreibe("INSERT INTO invite_stats (user_id, completed_invites) VALUES (?, 5)", EINLADER)
        await invite_store.mark_invite_pending_flag(nummer, inviter=True)
        view = bot.InviteConfirmationView(nummer, need_admin_gate=False)
        interaction = MagicMock(name="interaction")
        interaction.user.id = NEUER
        interaction.response.defer = AsyncMock()
        interaction.message.edit = AsyncMock()
        with patch("bot._maybe_register_durable_message", new=AsyncMock()) as merken:
            await view._cb_invitee(interaction)
        neue_view = interaction.message.edit.await_args.kwargs["view"]
        self.addCleanup(neue_view.stop)
        self.assertIn("invite_conf:adm", [knopf.custom_id for knopf in neue_view.children])
        merken.assert_awaited_once()
        self.assertTrue(view.is_finished())


class BelohnungstextTests(unittest.TestCase):
    def test_text_kommt_aus_der_konfiguration(self) -> None:
        """/eingeladen versprach noch eine Karte, die es seit v2.5.0 nicht mehr gibt."""
        text = level_player.belohnungs_uebersicht()
        self.assertIn("Captain America", text)
        self.assertIn("Scarlet Witch", text)
        self.assertNotIn("Iron-Man", text)


if __name__ == "__main__":
    unittest.main()
