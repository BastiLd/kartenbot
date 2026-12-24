"""Kartenwahl, Abbrechen und Aufräumen rund um Herausforderungen und Missionen."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot
import game_ui_texts
from botcommands.gameplay_commands import register_gameplay_commands
from karten import karten
from services import afk_tracker
from services.request_store import create_fight_request, create_mission_request, get_pending_mission_requests
from services.runtime_store import save_managed_thread
from services.user_data import add_karte_amount
from tests.db_hilfe import MitEigenerDatenbank

A, B = 111, 222
ALLE = [str(karte["name"]) for karte in karten]


class _Thread(discord.Thread):
    """Attrappe, die den ``isinstance``-Test besteht, ohne dass Discord nötig ist."""

    __slots__ = ("guild", "id", "parent_id", "nachrichten", "__dict__")

    def __init__(self, nummer: int = 500):  # ohne super().__init__, das braucht eine Verbindung
        self.id = nummer
        self.parent_id = 2
        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id = 1
        self.nachrichten: list[str] = []

    async def send(self, content=None, **_kwargs):
        self.nachrichten.append(str(content))
        return SimpleNamespace(id=1, channel=self)

    async def add_user(self, _user):
        return None


def _klick(user_id: int, *, channel=None) -> MagicMock:
    it = MagicMock(name="interaction")
    it.user.id = user_id
    it.user.mention = f"<@{user_id}>"
    it.guild.id = 1
    it.channel = channel or MagicMock(name="channel")
    it.message.content = "Ursprünglicher Text"
    it.message.edit = AsyncMock()
    for name in ("send_message", "defer", "edit_message"):
        setattr(it.response, name, AsyncMock())
    it.followup.send = AsyncMock()
    return it


def _knoepfe(view) -> dict[str, discord.ui.Button]:
    return {k.custom_id.split(":")[1]: k for k in view.children if isinstance(k, discord.ui.Button)}


def _namen(view) -> list[str]:
    return [option.value for option in view.select.options]


class BlaetternTests(unittest.IsolatedAsyncioTestCase):
    """Wer mehr als 25 Helden hatte, konnte die übrigen in Missionen nie auswählen."""

    def _ansichten(self):
        self.assertGreater(len(ALLE), 25)
        yield bot.MissionStartCardSelectView(A, {"waves": 4}, is_admin=False, user_karten=ALLE)
        yield bot.MissionNewCardSelectView(
            A, [(name, 1) for name in ALLE], mission_state={"selected_card_name": ALLE[-1]}
        )
        yield bot.FightCardSelectView(
            B, A, ALLE[0], ALLE, origin_channel_id=None, thread_id=None, thread_created=False
        )

    async def test_alle_helden_sind_erreichbar(self) -> None:
        for view in self._ansichten():
            with self.subTest(view=type(view).__name__):
                gesehen = list(_namen(view))
                self.assertLessEqual(len(gesehen), 25)
                self.assertTrue(_knoepfe(view)["prev"].disabled)
                await _knoepfe(view)["next"].callback(_klick(A))
                gesehen += _namen(view)
                self.assertTrue(_knoepfe(view)["next"].disabled)
                self.assertEqual(len(gesehen), len(set(gesehen)), "keine Karte doppelt")
                self.assertEqual({bot.base_card_name(name, cards=karten) for name in ALLE}, set(gesehen))
                view.stop()

    async def test_nur_der_spieler_selbst_blaettert(self) -> None:
        view = next(self._ansichten())
        vorher, fremd = _namen(view), _klick(999)
        await _knoepfe(view)["next"].callback(fremd)
        self.assertEqual(_namen(view), vorher)
        fremd.response.send_message.assert_awaited_once()
        view.stop()

    async def test_nach_neustart_gleiche_knopf_kennungen(self) -> None:
        """An den custom_ids erkennt Discord die Knöpfe alter Nachrichten."""
        self.assertEqual([view.select.custom_id for view in self._ansichten()], [
            "mission_card_select:start", "mission_new_card_select:pick", "fight_card_select:pick",
        ])

    async def test_seite_uebersteht_den_neustart(self) -> None:
        for view in self._ansichten():
            with self.subTest(view=type(view).__name__):
                await _knoepfe(view)["next"].callback(_klick(A))
                neu = await bot._restore_durable_view_instance(
                    guild_id=1, channel=None, view_kind=view.durable_view_kind, payload=view.durable_payload()
                )
                self.assertEqual(_namen(neu), _namen(view))
                self.assertEqual(neu.durable_payload(), view.durable_payload())


class StyleWahlTests(unittest.IsolatedAsyncioTestCase):
    async def test_style_waehlen_oder_zurueck(self) -> None:
        view = bot.MissionStartCardSelectView(
            A, {"waves": 1}, is_admin=False, user_karten=["Alpha_Iron-Man", "Standard_Iron-Man", "Hulk"]
        )
        view.select._values = ["Iron-Man"]
        await view.select_callback(_klick(A))
        self.assertEqual(set(_namen(view)), {"Alpha_Iron-Man", "Standard_Iron-Man"})

        zurueck = _klick(A)
        await _knoepfe(view)["back"].callback(zurueck)
        self.assertIn("Hulk", _namen(view))
        self.assertEqual(zurueck.response.edit_message.await_args.kwargs["content"], "Ursprünglicher Text")

        view.select._values = ["Iron-Man"]
        await view.select_callback(_klick(A))
        view.select._values = ["Alpha_Iron-Man"]
        with patch("bot._launch_mission_encounter_preview_or_wave", AsyncMock()) as start:
            await view.select_callback(_klick(A))
        self.assertEqual(start.await_args.args[1]["selected_card_name"], "Alpha_Iron-Man")
        self.assertTrue(view.is_finished())


    async def test_scheitert_der_start_bleibt_das_menue_benutzbar(self) -> None:
        view = bot.MissionStartCardSelectView(A, {"waves": 1}, is_admin=False, user_karten=["Hulk"])
        view.select._values = ["Hulk"]
        klick = _klick(A)
        with patch("bot._launch_mission_encounter_preview_or_wave", AsyncMock(side_effect=RuntimeError("Discord weg"))):
            with self.assertRaises(RuntimeError):
                await view.select_callback(klick)
        klick.message.edit.assert_not_awaited()
        self.assertFalse(view.is_finished())
        with patch("bot._launch_mission_encounter_preview_or_wave", AsyncMock()) as start:
            await view.select_callback(klick)
        start.assert_awaited_once()
        klick.message.edit.assert_awaited_once_with(view=None)


class HerausforderungTests(MitEigenerDatenbank):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.thread = _Thread()
        self.gesendet: list[dict] = []

        async def sende(_it, kanal, **kwargs):
            self.gesendet.append(kwargs)
            return SimpleNamespace(id=77, channel=kanal)

        for ziel, ersatz in {
            "bot._safe_send_channel": sende,
            "bot._resolve_thread_channel_or_fallback": AsyncMock(return_value=self.thread),
            "bot._get_member_safe": AsyncMock(side_effect=lambda _g, uid: SimpleNamespace(id=uid, mention=f"<@{uid}>")),
            "bot._maybe_delete_fight_thread": AsyncMock(),
        }.items():
            p = patch(ziel, new=ersatz)
            p.start()
            self.addCleanup(p.stop)

    async def _herausforderung(self, *, karten_von_b: bool = True):
        if karten_von_b:
            await add_karte_amount(B, "Hulk", 1)
        nummer = await create_fight_request(
            guild_id=1, origin_channel_id=2, message_channel_id=500, thread_id=500, thread_created=True,
            challenger_id=A, challenged_id=B, challenger_card="Hulk",
        )
        await afk_tracker.create_challenge_state(f"challenge:{nummer}", 500, A, B, now=1000)
        view = bot.ChallengeResponseView(
            A, B, "Hulk", request_id=nummer, origin_channel_id=2, thread_id=500, thread_created=True
        )
        klick = _klick(B, channel=self.thread)
        await view.accept.callback(klick)
        return nummer, klick

    async def test_nach_dem_annehmen_laeuft_die_erinnerung_neu_an(self) -> None:
        nummer, klick = await self._herausforderung()
        klick.message.edit.assert_awaited_once_with(view=None)
        stand = await afk_tracker.load_state(f"challenge:{nummer}")
        self.assertGreater(stand.last_action_at, 1000)
        wahl = self.gesendet[-1]["view"]
        self.assertIsInstance(wahl, bot.FightCardSelectView)
        wahl.select._values = ["Hulk"]
        with patch("bot._start_fight_battle_from_card_selection", AsyncMock()) as start:
            await wahl.select_callback(_klick(B, channel=self.thread))
        start.assert_awaited_once()
        self.assertIsNone(await afk_tracker.load_state(f"challenge:{nummer}"))

    async def test_beide_koennen_noch_abbrechen(self) -> None:
        for wer in (A, B):
            with self.subTest(wer=wer):
                nummer, _klick_b = await self._herausforderung()
                wahl = self.gesendet[-1]["view"]
                await _knoepfe(wahl)["cancel"].callback(_klick(wer, channel=self.thread))
                self.assertIn(f"<@{wer}> abgebrochen", self.gesendet[-1]["content"])
                self.assertIsNone(await afk_tracker.load_state(f"challenge:{nummer}"))
                bot._maybe_delete_fight_thread.assert_awaited_with(500, True)
                self.assertTrue(wahl.is_finished())

    async def test_unbeteiligte_koennen_nicht_abbrechen(self) -> None:
        nummer, _klick_b = await self._herausforderung()
        wahl = self.gesendet[-1]["view"]
        await _knoepfe(wahl)["cancel"].callback(_klick(999, channel=self.thread))
        self.assertFalse(wahl.is_finished())
        self.assertIsNotNone(await afk_tracker.load_state(f"challenge:{nummer}"))
        wahl.stop()

    async def test_ohne_karten_bleibt_keine_erinnerung_zurueck(self) -> None:
        nummer, _klick_b = await self._herausforderung(karten_von_b=False)
        self.assertIsNone(await afk_tracker.load_state(f"challenge:{nummer}"))


class MissionsThreadTests(MitEigenerDatenbank):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.thread = _Thread(600)
        await save_managed_thread(thread_id=600, guild_id=1, kind=bot.THREAD_KIND_MISSION)
        await self.schreibe("INSERT INTO guild_allowed_channels (guild_id, channel_id) VALUES (1, 2)")
        p = patch("bot._maybe_delete_fight_thread", new=AsyncMock())
        self.schliessen = p.start()
        self.addCleanup(p.stop)

    async def _anfrage(self, *, kanal: int = 600) -> int:
        return await create_mission_request(
            guild_id=1, channel_id=kanal, user_id=A, mission_data={}, visibility="private", is_admin=False
        )

    async def test_ablehnen_schliesst_den_thread(self) -> None:
        view = bot.MissionAcceptView(A, {}, request_id=await self._anfrage(), visibility="private", is_admin=False)
        klick = _klick(A, channel=self.thread)
        await view.decline.callback(klick)
        self.schliessen.assert_awaited_once_with(600, True)
        klick.message.edit.assert_awaited_once_with(view=None)

    async def test_vor_dem_start_abbrechen_kostet_nichts(self) -> None:
        view = bot.MissionStartCardSelectView(A, {"waves": 1}, is_admin=False, user_karten=["Hulk"])
        with patch("bot._safe_send_channel", AsyncMock()) as senden:
            await _knoepfe(view)["cancel"].callback(_klick(A, channel=self.thread))
        self.assertEqual(senden.await_args.kwargs["content"], game_ui_texts.MISSION_VOR_START_ABGEBROCHEN)
        self.schliessen.assert_awaited_once_with(600, True)
        self.assertEqual(await bot.get_mission_count(A), 0)

    async def test_ohne_karten_wird_der_thread_geschlossen(self) -> None:
        klick = _klick(A, channel=self.thread)
        with patch("bot._safe_send_channel", AsyncMock()):
            await bot._begin_mission_thread_flow(klick, {}, False)
        self.schliessen.assert_awaited_once_with(600, True)

    async def test_fremde_threads_werden_nie_geschlossen(self) -> None:
        await bot._close_mission_thread(_Thread(601))
        self.schliessen.assert_not_awaited()

    async def _mission(self, *, gesendet: bool):
        """Der ganze Befehl /mission."""
        nachricht = MagicMock(spec=discord.Message)
        nachricht.id, nachricht.channel = 77, self.thread

        async def waehle_sofort(auswahl) -> bool:
            auswahl.value = "operation_hexenfeuer"
            return False

        baum = MagicMock()
        baum.tree.command = lambda **_kw: (lambda funktion: funktion)
        klick = _klick(A)
        klick.guild_id = 1
        with patch.multiple(
            bot,
            is_channel_allowed=AsyncMock(return_value=True), is_admin=AsyncMock(return_value=False),
            is_alpha_enabled=AsyncMock(return_value=False), _send_ephemeral=AsyncMock(),
            _create_required_private_mission_thread=AsyncMock(return_value=self.thread),
            _safe_send_channel=AsyncMock(return_value=nachricht if gesendet else None),
            _fetch_channel_or_none=AsyncMock(return_value=self.thread),
        ), patch.object(discord.ui.View, "wait", new=waehle_sofort):
            befehl = register_gameplay_commands(baum, bot.build_command_api(vars(bot)))["mission"]
            await befehl(klick)
            hinweise = [str(a.kwargs.get("content")) for a in bot._send_ephemeral.await_args_list]
        return hinweise, [str(a) for a in klick.followup.send.await_args_list]

    async def test_nicht_gesendete_mission_sperrt_den_befehl_nicht(self) -> None:
        """Sonst hieß es danach „noch eine Mission offen“, aber im Thread standen keine Knöpfe."""
        _hinweise, antworten = await self._mission(gesendet=False)
        self.assertIn("nicht gesendet", antworten[-1])
        self.assertEqual(await get_pending_mission_requests(), [])
        self.schliessen.assert_awaited_once_with(600, True)

        hinweise, _antworten = await self._mission(gesendet=True)
        self.assertEqual(hinweise, [])
        self.assertEqual(len(await get_pending_mission_requests()), 1)

        hinweise, _antworten = await self._mission(gesendet=True)
        self.assertIn("noch eine Mission offen", hinweise[0])
        self.assertEqual(len(await get_pending_mission_requests()), 1)

    async def test_alte_anfrage_ohne_nachricht_laeuft_ab(self) -> None:
        nummer = await self._anfrage()
        with patch("bot._fetch_channel_or_none", AsyncMock(return_value=self.thread)):
            self.assertIs(await bot._find_open_mission_thread(1, A), self.thread, "wird gerade erst angelegt")
            await self.schreibe("UPDATE mission_requests SET created_at = created_at - 500 WHERE id = ?", nummer)
            self.assertIsNone(await bot._find_open_mission_thread(1, A))

    async def test_offene_mission_wird_gefunden(self) -> None:
        await self._anfrage()
        with patch("bot._fetch_channel_or_none", AsyncMock(return_value=self.thread)):
            self.assertIs(await bot._find_open_mission_thread(1, A), self.thread)
            self.assertIsNone(await bot._find_open_mission_thread(1, B))
            self.assertIsNone(await bot._find_open_mission_thread(2, A))

    async def test_gesperrter_kanal_blockiert_nicht(self) -> None:
        """Dort reagiert der Bot auf keinen Klick mehr. Die Mission wäre für immer „noch offen“."""
        await self._anfrage()
        await self.schreibe("DELETE FROM guild_allowed_channels")
        with patch("bot._fetch_channel_or_none", AsyncMock(return_value=self.thread)):
            self.assertIsNone(await bot._find_open_mission_thread(1, A))
        self.assertEqual(await get_pending_mission_requests(), [])

    async def test_geloeschter_thread_blockiert_nicht(self) -> None:
        await self._anfrage()
        with patch("bot._fetch_channel_or_none", AsyncMock(return_value=None)):
            self.assertIsNone(await bot._find_open_mission_thread(1, A))
        self.assertEqual(await get_pending_mission_requests(), [])

    async def test_stoerung_verwirft_die_offene_mission_nicht(self) -> None:
        await self._anfrage()
        with patch("bot._fetch_channel_or_none", AsyncMock(side_effect=bot.DiscordUnavailable("503"))):
            self.assertIsNone(await bot._find_open_mission_thread(1, A))
        self.assertEqual(len(await get_pending_mission_requests()), 1)


class StartBeiStoerungTests(MitEigenerDatenbank):
    """Kommt die Kampf-Nachricht nicht an, ist nichts verbraucht, und der Knopf bleibt."""

    def _vorschau(self) -> bot.MissionEncounterPreviewView:
        mission = bot.build_mission_from_operation("operation_hexenfeuer", mission_number=1)
        return bot.MissionEncounterPreviewView(A, {
            "mission_data": mission, "selected_card_name": "Hulk", "next_wave": 1, "total_waves": 4, "is_admin": False,
        }, "lackeys")

    async def test_mission(self) -> None:
        view, klick = self._vorschau(), _klick(A)
        with patch("bot.asyncio.sleep", AsyncMock()), patch("bot._safe_send_channel", AsyncMock(return_value=None)):
            await view._cb_start(klick)
        self.assertEqual(await bot.get_mission_count(A), 0, "zählt nicht zum Tageslimit")
        self.assertFalse(view.is_finished())
        klick.message.edit.assert_not_awaited()

        with patch("bot._safe_send_channel", AsyncMock()):
            await view._cb_start(klick)
        self.assertEqual(await bot.get_mission_count(A), 1)
        self.assertTrue(view.is_finished())
        klick.message.edit.assert_awaited_once_with(view=None)

    async def test_kurze_stoerung_merkt_niemand(self) -> None:
        nachricht = object()
        with patch("bot.asyncio.sleep", AsyncMock()), patch(
            "bot._safe_send_channel", AsyncMock(side_effect=[None, None, nachricht])
        ):
            self.assertIs(await bot._send_or_fail(_klick(A), None, content="x"), nachricht)

    async def test_kampf(self) -> None:
        nummer = 5
        await afk_tracker.create_challenge_state(f"challenge:{nummer}", 500, A, B)
        view = bot.FightCardSelectView(
            A, B, "Hulk", ["Hulk"], origin_channel_id=None, thread_id=None, thread_created=False, request_id=nummer
        )
        view.select._values = ["Hulk"]
        klick = _klick(B)
        klick.guild.get_member = lambda uid: SimpleNamespace(id=uid, mention=f"<@{uid}>", display_name=str(uid))
        with patch("bot.asyncio.sleep", AsyncMock()), patch("bot._safe_send_channel", AsyncMock(return_value=None)):
            await view.select_callback(klick)
        self.assertFalse(view.is_finished())
        self.assertIsNotNone(await afk_tracker.load_state(f"challenge:{nummer}"), "die Erinnerung läuft weiter")
        view.stop()


class BelohnungTests(unittest.TestCase):
    def _belohnung(self, nummer: int = 1, *, wer: int = A, operation: str = "operation_hexenfeuer", admin=False) -> str:
        return bot.build_mission_from_operation(
            operation, mission_number=nummer, is_admin=admin, user_id=wer
        )["reward_card"]["name"]

    def test_neu_aufrufen_aendert_die_belohnung_nicht(self) -> None:
        """Vorher rief man /mission so lange auf, bis die Wunschkarte kam."""
        operationen = [option.value for option in bot.mission_operation_options()]
        self.assertGreater(len(operationen), 1)
        self.assertEqual(len({self._belohnung(operation=o) for o in operationen for _ in range(5)}), 1)

    def test_andere_spieler_tage_und_nummern_bekommen_anderes(self) -> None:
        self.assertGreater(len({self._belohnung(wer=1000 + i) for i in range(40)}), 5)
        self.assertGreater(len({self._belohnung(nummer=i) for i in range(40)}), 5)
        tage = set()
        for tag in range(40):
            with patch("bot.berlin_midnight_epoch", return_value=tag * 86400):
                tage.add(self._belohnung())
        self.assertGreater(len(tage), 5)

    def test_admins_behalten_den_zufall(self) -> None:
        self.assertGreater(len({self._belohnung(admin=True) for _ in range(60)}), 3)


if __name__ == "__main__":
    unittest.main()
