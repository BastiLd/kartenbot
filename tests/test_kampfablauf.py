"""Kampfregeln und Klick-Sperre: Fehler aus der Durchsicht vom Dezember 2026.

Alle Züge laufen über die echten Ansichten (BattleView, MissionBattleView), nur Discord
und die Datenbank sind nachgeahmt.
"""
from __future__ import annotations

import asyncio
import random
import unittest
from unittest.mock import AsyncMock, patch

import bot
import mission_enemies
from tests.view_harness import _neutralize_io, make_battle_view, make_interaction, make_mission_view

ICH, ANDERER, BOT = 111, 222, 0


def _index(view, spieler: int, name: str) -> int:
    for i, attacke in enumerate(view._attacks_for(spieler)):
        if attacke["name"] == name:
            return i
    raise AssertionError(f"{name} fehlt")


class _KampfTest(unittest.IsolatedAsyncioTestCase):
    """Schaltet Statistik, Mitschrift und Verstärkungen ab. Jeder Zufallswert steht fest."""

    def setUp(self) -> None:
        # make_interaction liefert keine echte discord.Message, die Ansicht schickt
        # deshalb eine neue. Auf ihr zieht dann auch der Bot.
        nachricht = make_interaction(ICH).message
        nachricht.guild = nachricht.channel = None
        for ziel, name, ersatz in (
            (bot, "get_card_buffs", AsyncMock(return_value=[])),
            (bot, "_log_event_safe", AsyncMock()),
            (bot, "_safe_send_channel", AsyncMock(return_value=nachricht)),
            (bot.move_log, "merke_lage", lambda *_a: None),
            (bot.move_log, "schreibe_gemerkten_zug", AsyncMock()),
            (bot.move_log, "setze_ausgang", AsyncMock()),
        ):
            flicken = patch.object(ziel, name, ersatz)
            flicken.start()
            self.addCleanup(flicken.stop)
        self.zufall(0.5)

    def zufall(self, wert: float) -> None:
        """0.5: keine kritischen Treffer, alle sicheren Effekte treffen."""
        flicken = patch.object(random, "random", return_value=wert)
        flicken.start()
        self.addCleanup(flicken.stop)

    def _gegner(self, getter, name: str) -> dict:
        return next(g for g in getter() if g["name"] == name)

    def _mission(self, held: str, gegner: dict):
        karte = bot.build_runtime_card(held, cards=bot.karten)
        view = _neutralize_io(bot.MissionBattleView(karte, gegner, ICH, 1, 4, mission_data={}))
        view._complete_wave = AsyncMock()
        return view

    async def zug(self, view, wer: int, name: str):
        """Ein Zug über den Knopf. Liefert den verursachten Schaden am Gegner."""
        interaktion = make_interaction(wer)
        ziel = next(i for i in view._hp_by_player if i != wer)
        vorher = view._hp_for(ziel)
        await view.execute_attack(interaktion, _index(view, wer, name))
        return vorher - view._hp_for(ziel)


class KlickSperreTests(_KampfTest):
    def _langsam(self, wer: int):
        """Interaktion, die wie echtes Discord beim Bestätigen kurz abgibt."""
        interaktion = make_interaction(wer)
        interaktion.response.is_done.return_value = False

        async def _warte(*_a, **_k):
            await asyncio.sleep(0.01)

        interaktion.response.defer.side_effect = _warte
        interaktion.message.edit.side_effect = _warte
        return interaktion

    async def test_doppelklick_im_1v1_ist_nur_ein_angriff(self) -> None:
        view = make_battle_view("Hulk", "Groot")
        eins, zwei = self._langsam(ICH), self._langsam(ICH)
        await asyncio.gather(view.execute_attack(eins, 0), view.execute_attack(zwei, 0))
        self.assertEqual(view.round_counter, 1)
        self.assertEqual(view.current_turn, ANDERER, "Der Gegner darf seinen Zug nicht verlieren")
        self.assertIn("letzte Klick", str(zwei.response.send_message.await_args))

    async def test_doppelklick_beim_sieg_zahlt_nur_einmal(self) -> None:
        view = make_mission_view("Hulk", "Groot")
        view._complete_wave = AsyncMock()
        view.bot_hp = 1
        await asyncio.gather(*(view.execute_attack(self._langsam(ICH), 0) for _ in range(3)))
        view._complete_wave.assert_awaited_once()

    async def test_klick_nach_dem_ende_zaehlt_nicht(self) -> None:
        view = make_mission_view("Hulk", "Groot")
        view._complete_wave = AsyncMock()
        view.stop()
        await view.execute_attack(self._langsam(ICH), 0)
        self.assertEqual(view.round_counter, 0)

    async def test_abbrechen_wartet_den_gegnerzug_ab(self) -> None:
        view = make_mission_view("Hulk", "Groot")
        view._complete_wave = AsyncMock()
        laeuft = asyncio.Event()

        async def _gegnerzug(*_a, **_k):
            laeuft.set()
            await asyncio.sleep(0.02)

        view._run_enemy_turns = _gegnerzug
        abbruch = self._langsam(ICH)
        angriff = asyncio.create_task(view.execute_attack(self._langsam(ICH), 0))
        await laeuft.wait()
        knopf = next(k for k in view.children if getattr(k, "custom_id", "") == "mission_battle:cancel")
        await knopf.callback(abbruch)
        await angriff
        view._complete_wave.assert_not_awaited()
        self.assertFalse(view.is_finished())
        # Danach geht es wie gewohnt.
        await knopf.callback(self._langsam(ICH))
        view._complete_wave.assert_awaited_once()

    async def test_mission_startet_bei_doppelklick_nur_einmal(self) -> None:
        mission = bot.build_mission_from_operation("operation_hexenfeuer", mission_number=1, is_admin=False)
        stand = {"mission_data": mission, "selected_card_name": "Hulk", "next_wave": 4, "total_waves": 4}
        with patch.object(bot, "_start_mission_wave_in_thread", AsyncMock()) as start:
            view = bot.MissionEncounterPreviewView(ICH, stand, "boss")
            await asyncio.gather(*(view._cb_start(self._langsam(ICH)) for _ in range(3)))
            await view._cb_start(self._langsam(ICH))
        start.assert_awaited_once()


class NachteileUndDauerTests(_KampfTest):
    async def test_unibeam_schwaecht_den_naechsten_angriff(self) -> None:
        view = make_battle_view("Iron-Man", "Groot")
        view.player2_hp = view.player2_max_hp = 500
        with patch.object(bot, "calculate_damage", side_effect=lambda dmg, buff: (20 + buff, False, 20, 20)):
            self.assertEqual(await self.zug(view, ICH, "Unibeamstrahl"), 20)
            await self.zug(view, ANDERER, view._attacks_for(ANDERER)[0]["name"])
            self.assertEqual(await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"]), 15)
            await self.zug(view, ANDERER, view._attacks_for(ANDERER)[0]["name"])
            self.assertEqual(await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"]), 20)

    async def test_schrumpfen_schwaecht_zwei_angriffe(self) -> None:
        view = make_battle_view("Ant-Man", "Groot")
        view.player2_hp = view.player2_max_hp = 500
        with patch.object(bot, "calculate_damage", side_effect=lambda dmg, buff: (20 + buff, False, 20, 20) if dmg != [0, 0] else (0, False, 0, 0)):
            await self.zug(view, ICH, "Schrumpfen")
            schaden = []
            for _ in range(3):
                await self.zug(view, ANDERER, view._attacks_for(ANDERER)[0]["name"])
                schaden.append(await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"]))
        self.assertEqual(schaden, [15, 15, 20])

    async def test_beweisaufnahme_bricht_das_naechste_ausweichen(self) -> None:
        view = make_battle_view("She-Hulk", "Spider-Man")
        await self.zug(view, ICH, "Beweisaufnahme")
        await self.zug(view, ANDERER, "Spinnensinn")
        eigene_hp = view.player1_hp
        schaden = await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"])
        self.assertGreater(schaden, 0, "Das Ausweichen ist abgeschaltet")
        self.assertEqual(view.player1_hp, eigene_hp, "kein Konter")
        self.assertEqual(view.active_effects[ANDERER], [], "danach ist der Effekt vorbei")

    async def test_taktisches_manoever_wirkt_genau_zwei_angriffe(self) -> None:
        for gegen in (ANDERER, BOT):
            with self.subTest(gegen=gegen):
                view = make_battle_view("Cyclops", "Hulk", p2_id=gegen)
                view.player2_hp = view.player2_max_hp = 900
                view.player1_hp = view.player1_max_hp = 900
                view._choose_bot_attack_index = lambda _a: 0
                with patch.object(bot, "calculate_damage", side_effect=lambda dmg, buff: (20 + buff, False, 20, 20) if dmg != [0, 0] else (0, False, 0, 0)):
                    await self.zug(view, ICH, "Taktisches Manöver")
                    schaden = []
                    for _ in range(3):
                        if gegen:
                            await self.zug(view, ANDERER, view._attacks_for(ANDERER)[0]["name"])
                        schaden.append(await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"]))
                self.assertEqual(schaden, [25, 25, 20])

    async def test_hex_fluch_haelt_zwei_runden(self) -> None:
        view = make_battle_view("Scarlet Witch", "Captain America")
        view.player1_hp = view.player1_max_hp = 900
        await self.zug(view, ICH, "Hex-Fluch")
        view._set_hp_for(ANDERER, 100)
        for runde in range(2):
            view._cooldowns_for(ANDERER).clear()
            await self.zug(view, ANDERER, "Inspiration")
            self.assertEqual(view.player2_hp, 100 - 15 * (runde + 1), "keine Heilung, 15 Schaden")
            view._cooldowns_for(ICH).clear()
            view.current_turn = ANDERER
        view._cooldowns_for(ANDERER).clear()
        await self.zug(view, ANDERER, "Inspiration")
        self.assertGreater(view.player2_hp, 70, "danach heilt es wieder")

    async def test_taktische_analyse_sperrt_wirklich_eine_runde(self) -> None:
        view = make_battle_view("Mr. Fantastic", "Hulk")
        with patch.object(random, "choice", side_effect=lambda werte: werte[0]):
            await self.zug(view, ICH, "Taktische Analyse")
        gesperrt = [i for i, runden in view.attack_cooldowns[ANDERER].items() if runden > 0]
        self.assertEqual(len(gesperrt), 1, "beim Zugbeginn des Gegners ist die Fähigkeit noch gesperrt")


class SchutzUndHeilungTests(_KampfTest):
    async def test_sues_schild_haelt_einen_angriff(self) -> None:
        view = make_battle_view("Sue Storm", "Hulk")
        await self.zug(view, ICH, "Unsichtbarer Schutz")
        self.assertEqual(await self.zug(view, ANDERER, "Smash"), 0)
        self.assertEqual(view.player2_hp, view.player2_max_hp - 12, "beim Zerbrechen 12 Rückschaden")
        view.current_turn = ANDERER
        self.assertGreater(await self.zug(view, ANDERER, "Smash"), 0, "der zweite Angriff trifft")

    async def test_chaos_sturm_stoppt_auch_regeneration(self) -> None:
        view = make_battle_view("Carnage", "Wolverine")
        view._set_hp_for(ANDERER, 60)
        view.active_effects[ANDERER] = [
            {"type": "regen", "duration": 3, "heal": [10, 12], "applier": ANDERER},
            {"type": "bleeding", "duration": 9, "damage": 0, "applier": 999},
            {"type": "bleeding", "duration": 9, "damage": 6, "applier": 999},
            {"type": "disable_enemy_heal_if_bleeding", "turns": 3, "applier": ICH},
        ]
        view.current_turn = ANDERER
        await self.zug(view, ANDERER, view._attacks_for(ANDERER)[0]["name"])
        self.assertEqual(view.player2_hp, 60)

    async def test_wer_sich_selbst_besiegt_heilt_sich_nicht_zurueck(self) -> None:
        view = make_battle_view("Captain America", "Thor")
        view._finish_fight = AsyncMock()
        view.player1_hp = 10
        view.active_effects[ICH].append({"type": "enemy_special_self_damage", "amount": 12, "turns": 1, "applier": ANDERER})
        await self.zug(view, ICH, "Inspiration")
        self.assertEqual(view.player1_hp, 0)

    async def test_trefferheilung_nur_bei_treffern(self) -> None:
        view = make_battle_view("Hulk", "Spider-Man")
        view.player1_hp = 50
        await self.zug(view, ICH, "Gamma-Wut")
        await self.zug(view, ANDERER, "Spinnensinn")
        await self.zug(view, ICH, "Smash")
        self.assertLess(view.player1_hp, 50, "ausgewichen: Konter statt Heilung")

    async def test_verbesserung_wirkt_bei_mehrfachtreffern(self) -> None:
        view = make_battle_view("Hawkeye", "Groot")
        attacke = view._attacks_for(ICH)[_index(view, ICH, "Triple Arrow")]
        werte = [view.roll_attack_damage(attacke, attacke["damage"], 0, 1.0, False, False, max_only_bonus=15) for _ in range(300)]
        self.assertGreater(max(w[0] for w in werte), 39)
        self.assertEqual({(w[2], w[3]) for w in werte}, {(27, 54)}, "Anzeige und Wurf passen zusammen")
        self.assertEqual(view.roll_attack_damage(attacke, attacke["damage"], 0, 1.0, True, False, max_only_bonus=15)[0], 54)


class KampfendeTests(_KampfTest):
    async def test_bei_doppeltem_ko_gewinnt_der_angreifer(self) -> None:
        for angreifer in (ICH, ANDERER):
            with self.subTest(angreifer=angreifer):
                view = make_battle_view("Carnage", "Carnage")
                view._post_winner_public = AsyncMock()
                view._send_feedback_prompt = AsyncMock()
                view.player1_hp = view.player2_hp = 10
                view.current_turn = angreifer
                await self.zug(view, angreifer, "Wahnsinniger Ausbruch")
                self.assertEqual((view.player1_hp, view.player2_hp), (0, 0))
                bot.move_log.setze_ausgang.assert_awaited_with(view.session_id, angreifer)

    async def test_bot_zug_wird_gespeichert(self) -> None:
        view = make_battle_view("Hulk", "Groot", p2_id=BOT)
        staende = []

        async def _merke(*_a, **_k):
            staende.append((view.current_turn, view.round_counter))

        view.persist_session = _merke
        await self.zug(view, ICH, "Smash")
        self.assertEqual(staende[-1], (ICH, 2), "der letzte gespeicherte Stand ist der nach dem Bot-Zug")


class KampfGegenDenBotTests(_KampfTest):
    async def test_bot_regeneriert(self) -> None:
        view = make_battle_view("Hulk", "Groot", p2_id=BOT)
        view.player2_hp = 50
        view.current_turn = BOT
        view._choose_bot_attack_index = lambda attacken: _index(view, BOT, "Wachstumsschub")
        nachricht = make_interaction(ICH).message
        await view.execute_bot_attack(nachricht)
        view._choose_bot_attack_index = lambda attacken: 0
        view.current_turn = BOT
        await view.execute_bot_attack(nachricht)
        self.assertGreaterEqual(view.player2_hp, 62)

    async def test_mindestschaden_gilt_auch_fuer_den_bot(self) -> None:
        view = make_battle_view("Scarlet Witch", "Hulk", p2_id=BOT)
        view._choose_bot_attack_index = lambda attacken: _index(view, BOT, "Smash")
        minimum = view._attacks_for(BOT)[_index(view, BOT, "Smash")]["damage"][0]
        self.zufall(0.0)  # sonst immer ein kritischer Treffer mit Höchstschaden
        vorher = view.player1_hp
        await self.zug(view, ICH, "Wahrscheinlichkeits-Verzerrung")
        self.assertEqual(vorher - view.player1_hp, minimum)

    async def test_loki_kopiert_den_bot_und_behaelt_seine_abklingzeit(self) -> None:
        view = make_battle_view("Loki", "Black Widow", p2_id=BOT)
        view._choose_bot_attack_index = lambda attacken: _index(view, BOT, "Taser")
        await self.zug(view, ICH, view._attacks_for(ICH)[0]["name"])
        self.assertEqual(view.last_special_attack[BOT]["attack_name"], "Taser")
        view._choose_bot_attack_index = lambda attacken: 0
        self.assertGreater(await self.zug(view, ICH, "Gedankenkontrolle"), 0)
        # 6 Runden, eine davon ist beim Zugwechsel schon abgezogen.
        self.assertEqual(view.attack_cooldowns[ICH][_index(view, ICH, "Gedankenkontrolle")], 5)


class MissionsGegnerTests(_KampfTest):
    async def test_kopfstoss_trifft_und_betaeubt(self) -> None:
        gegner = self._gegner(mission_enemies.get_operation_goldener_kaefig_encounters, "Fisk Rechte-Hand")
        view = self._mission("Hulk", gegner)
        wahl = iter([_index(view, BOT, "Kopfstoß"), 0])
        view._choose_enemy_attack_index = lambda *_a: next(wahl)
        self.zufall(0.4)  # Betäubung hat 50 %
        text = await view._enemy_turn(make_interaction(ICH), None)
        self.assertIsNotNone(text)
        self.assertEqual(view.player_hp, view.player_max_hp - 25)
        self.assertTrue(view.stunned_next_turn[ICH])
        runden = view.round_counter
        view.stunned_next_turn[ICH] = True
        view._show_mission_state = AsyncMock()
        with patch.object(view, "_enemy_turn", AsyncMock(return_value="weiter")) as zug:
            await view._run_enemy_turns(make_interaction(ICH), None)
        self.assertEqual(zug.await_count, 2, "der betäubte Spieler setzt einmal aus")
        self.assertFalse(view.stunned_next_turn[ICH])
        self.assertEqual(view.round_counter, runden)

    async def test_felsenhaut_schuetzt_vor_betaeubung(self) -> None:
        gegner = self._gegner(mission_enemies.get_operation_goldener_kaefig_encounters, "Fisk Rechte-Hand")
        view = self._mission("The Thing", gegner)
        view._run_enemy_turns = AsyncMock()
        await view.execute_attack(make_interaction(ICH), _index(view, ICH, "Felsenhaut"))
        view._choose_enemy_attack_index = lambda *_a: _index(view, BOT, "Kopfstoß")
        self.zufall(0.0)
        await view._enemy_turn(make_interaction(ICH), None)
        self.assertFalse(view.stunned_next_turn[ICH])

    async def test_ausgewichen_heisst_nicht_betaeubt(self) -> None:
        gegner = self._gegner(mission_enemies.get_operation_goldener_kaefig_encounters, "Fisk Rechte-Hand")
        view = self._mission("Spider-Man", gegner)
        view._run_enemy_turns = AsyncMock()
        await self.zug(view, ICH, "Spinnensinn")
        view._choose_enemy_attack_index = lambda *_a: _index(view, BOT, "Kopfstoß")
        self.zufall(0.0)  # Betäubung träfe sicher
        await view._enemy_turn(make_interaction(ICH), None)
        self.assertEqual(view.player_hp, view.player_max_hp)
        self.assertFalse(view.stunned_next_turn[ICH])

    async def test_abklingzeiten_sinken_auch_wenn_der_gegner_sich_selbst_zerstoert(self) -> None:
        """Der Stand geht in die nächste Welle mit. Sonst wäre dort alles eine Runde länger gesperrt."""
        gegner = self._gegner(mission_enemies.get_operation_technischer_kollaps_encounters, "Kybernetischer Exo-Suit")
        view = self._mission("Hulk", gegner)
        view.bot_hp = 10
        view.user_attack_cooldowns.update({1: 2, 2: 3})
        view._choose_enemy_attack_index = lambda *_a: _index(view, BOT, "Selbstzerstörungs-Protokoll")
        self.assertIsNone(await view._enemy_turn(make_interaction(ICH), None))
        view._complete_wave.assert_awaited_once()
        self.assertEqual((view.user_attack_cooldowns[1], view.user_attack_cooldowns[2]), (1, 2))

    async def test_einfrieren_trifft_auch_den_gegner(self) -> None:
        """Loki kann den Betäubungsschuss kopieren. Dann müssen die Abklingzeiten des Gegners stehen bleiben."""
        view = self._mission("Loki", self._gegner(
            mission_enemies.get_operation_technischer_kollaps_encounters, "A.I.M. Techniker"))
        view.bot_attack_cooldowns[2] = 3
        bot._append_active_effect(view.active_effects, BOT, "cooldown_freeze", ICH, turns=1)
        view.reduce_cooldowns_bot()
        self.assertEqual(view.bot_attack_cooldowns[2], 3)
        view.reduce_cooldowns_bot()
        self.assertEqual(view.bot_attack_cooldowns[2], 2)

    async def test_baeren_umklammerung_halbiert_den_spieler(self) -> None:
        gegner = self._gegner(mission_enemies.get_operation_goldener_kaefig_encounters, "Fisk Rechte-Hand")
        view = self._mission("Hulk", gegner)
        view._choose_enemy_attack_index = lambda *_a: _index(view, BOT, "Bären-Umklammerung")
        await view._enemy_turn(make_interaction(ICH), None)
        view._run_enemy_turns = AsyncMock()
        vorher = view.bot_hp
        with patch.object(bot, "calculate_damage", return_value=(20, False, 20, 20)):
            await view.execute_attack(make_interaction(ICH), _index(view, ICH, "Smash"))
        self.assertEqual(vorher - view.bot_hp, 10)

    async def test_kingpin_heilt_sich_durch_gekaufte_informationen(self) -> None:
        gegner = self._gegner(mission_enemies.get_operation_goldener_kaefig_encounters, "Kingpin")
        view = self._mission("Hulk", gegner)
        view._run_enemy_turns = AsyncMock()
        view.bot_hp = 100
        view.mission_data["kingpin_information_pending"] = True
        with patch.object(bot, "calculate_damage", return_value=(20, False, 20, 20)):
            await view.execute_attack(make_interaction(ICH), _index(view, ICH, "Smash"))
        self.assertEqual(view.bot_hp, 120)

    async def test_abklingzeiten_einfrieren_und_verlaengern(self) -> None:
        techniker = self._gegner(mission_enemies.get_operation_technischer_kollaps_encounters, "A.I.M. Techniker")
        view = self._mission("Hulk", techniker)
        view.user_attack_cooldowns[2] = 4
        view._choose_enemy_attack_index = lambda *_a: _index(view, BOT, "Betäubungsschuss")
        await view._enemy_turn(make_interaction(ICH), None)
        self.assertEqual(view.user_attack_cooldowns[2], 4, "sinkt in dieser Runde nicht")
        view._choose_enemy_attack_index = lambda *_a: 0
        await view._enemy_turn(make_interaction(ICH), None)
        self.assertEqual(view.user_attack_cooldowns[2], 3)


class GegnerSchalterTests(_KampfTest):
    """``mission_enemies_use_all_attacks`` in namenconfig.py."""

    OPERATIONEN = (
        "operation_technischer_kollaps", "operation_gruener_terror",
        "operation_goldener_kaefig", "operation_hexenfeuer",
    )

    def _nie_gewaehlt(self, *, alle: bool) -> set[str]:
        nie = set()
        with patch.object(bot, "mission_enemies_use_all_attacks", return_value=alle):
            for operation in self.OPERATIONEN:
                mission = bot.build_mission_from_operation(operation, mission_number=1)
                for gegner in mission["encounters"]:
                    view = _neutralize_io(bot.MissionBattleView(
                        bot.build_runtime_card("Hulk", cards=bot.karten), gegner, ICH, 1, 4,
                        mission_data=mission, selected_card_name="Hulk"))
                    attacken = view._attacks_for(BOT)
                    standard = bot._standard_attack_index(attacken)
                    gewaehlt = set()
                    for anteil in (1.0, 0.5, 0.1):
                        view.bot_hp = max(1, int(view.bot_max_hp * anteil))
                        view.bot_attack_cooldowns.clear()
                        for _zug in range(12):
                            nummer = view._choose_enemy_attack_index(attacken, standard)
                            gewaehlt.add(nummer)
                            view.reduce_cooldowns_bot()
                            if attacken[nummer].get("cooldown_turns"):
                                view.start_attack_cooldown_bot(nummer, attacken[nummer]["cooldown_turns"])
                    nie |= {f"{gegner['name']}: {attacken[i]['name']}" for i in range(4) if i not in gewaehlt}
                    view.stop()
        return nie

    async def test_ausgeschaltet_bleibt_alles_wie_bisher(self) -> None:
        self.assertGreater(len(self._nie_gewaehlt(alle=False)), 25)

    async def test_eingeschaltet_kommt_jede_attacke_vor(self) -> None:
        self.assertEqual(self._nie_gewaehlt(alle=True), set())

    async def test_volle_lebenspunkte_heilt_niemand(self) -> None:
        view = self._mission("Hulk", self._gegner(mission_enemies.get_operation_technischer_kollaps_encounters, "M.O.D.O.K."))
        heilung = _index(view, BOT, "Berechnete Heilung")
        for i in range(4):
            if i not in (0, heilung):
                view.start_attack_cooldown_bot(i, 9)
        with patch.object(bot, "mission_enemies_use_all_attacks", return_value=True):
            self.assertEqual(view._choose_enemy_attack_index(view._attacks_for(BOT), 0), 0)
            view.bot_hp -= 40
            self.assertEqual(view._choose_enemy_attack_index(view._attacks_for(BOT), 0), heilung)


class LogImHintergrundTests(_KampfTest):
    """Der Zug wartet nicht mehr darauf, dass Discord das Kampf-Log geändert hat."""

    def _view(self, *, dauer: float = 0.0, fehler: list | None = None):
        view = make_battle_view("Hulk", "Groot")
        view._LOG_EDIT_PAUSE_SECONDS = 0.02
        self.geschrieben: list[str] = []
        fehler = fehler or []

        async def aendern(*, embed):
            await asyncio.sleep(dauer)
            if fehler:
                raise fehler.pop(0)
            self.geschrieben.append(embed.description)

        view.battle_log_message = AsyncMock()
        view.battle_log_message.edit.side_effect = aendern
        return view

    @staticmethod
    def _stand(text: str):
        return bot.discord.Embed(description=text)

    async def test_zug_ist_fertig_bevor_das_log_steht(self) -> None:
        view = self._view(dauer=0.3)
        await asyncio.wait_for(self.zug(view, ICH, "Smash"), timeout=0.25)
        self.assertEqual(self.geschrieben, [])
        await view._log_edit_task
        self.assertIn("Smash", self.geschrieben[-1])

    async def test_schnelle_zuege_werden_zusammengefasst_der_letzte_stand_bleibt(self) -> None:
        view = self._view(dauer=0.01)
        for nummer in range(6):
            view._update_battle_log_message(self._stand(f"Stand {nummer}"))
            await asyncio.sleep(0.002)
        await view._log_edit_task
        self.assertEqual(self.geschrieben[-1], "Stand 5")
        self.assertLess(len(self.geschrieben), 6)

    async def test_gebremst_von_discord_geht_nichts_verloren(self) -> None:
        bremse = type("Bremse", (Exception,), {"status": 429, "retry_after": 0.01})()
        view = self._view(fehler=[bremse])
        with patch.object(bot, "_rate_limit_delay_from_error", return_value=0.01):
            view._update_battle_log_message(self._stand("Stand 1"))
            await view._log_edit_task
        self.assertEqual(self.geschrieben, ["Stand 1"])

    async def test_serverfehler_beim_letzten_zug_wird_wiederholt(self) -> None:
        """Danach kommt kein Zug mehr, der den Stand nachholen könnte."""
        view = self._view(fehler=[RuntimeError("500"), RuntimeError("500")])
        with patch.object(bot, "_rate_limit_delay_from_error", return_value=0.01):
            view._update_battle_log_message(self._stand("Letzter Stand"))
            await view._log_edit_task
        self.assertEqual(self.geschrieben, ["Letzter Stand"])

    async def test_neu_gesendetes_log_bleibt_angemeldet(self) -> None:
        """Während die alte Nachricht noch geändert wird, sendet der Kampf das Log neu und löscht sie."""
        weg = bot.discord.NotFound(type("Antwort", (), {"status": 404, "reason": ""})(), "weg")
        view = self._view(dauer=0.03, fehler=[weg])
        view._update_battle_log_message(self._stand("Stand 1"))
        await asyncio.sleep(0.01)
        neue = view.battle_log_message = AsyncMock()
        await view._log_edit_task
        self.assertIs(view.battle_log_message, neue)
        view._update_battle_log_message(self._stand("Stand 2"))
        await view._log_edit_task
        neue.edit.assert_awaited_once()

    async def test_geloeschte_log_nachricht_stoppt_leise(self) -> None:
        weg = bot.discord.NotFound(type("Antwort", (), {"status": 404, "reason": ""})(), "weg")
        view = self._view(fehler=[weg])
        view._update_battle_log_message(self._stand("Stand 1"))
        await view._log_edit_task
        self.assertIsNone(view.battle_log_message)
        view._update_battle_log_message(self._stand("Stand 2"))
        self.assertEqual(view._battle_log_text_cache, "Stand 2", "für „Kampf-Log per DM“")


if __name__ == "__main__":
    unittest.main()
