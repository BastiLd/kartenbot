"""Jede Fähigkeit muss in jeder Kampfart etwas bewirken.

Es gibt vier Zugarten: Spieler und Bot im 1v1, Spieler und Gegner in Missionen.
Bis v2.5.0 hatte jede ihre eigene Kopie der Effekte. 17 Heldenfähigkeiten taten in
Missionen nichts, ebenso viele beim Bot im 1v1, und niemandem fiel es auf, weil das
Kampf-Log trotzdem „erfolgreich eingesetzt“ meldete.

Der Test spielt jede Attacke zweimal mit denselben Zufallszahlen durch: einmal wie in
den Kartendaten und einmal ohne ihre Zusatzwirkung. Der Kampfstand danach muss sich
unterscheiden.
"""
from __future__ import annotations

import asyncio
import random
import unittest
from unittest.mock import AsyncMock, patch

import bot
import mission_enemies
from karten import karten
from services.card_variants import build_runtime_card
from tests.view_harness import _neutralize_io, make_interaction

SPIELER, GEGENSPIELER = 111, 222

# Zusatzwirkungen, die nicht in "effects" stehen, sondern direkt an der Attacke.
ZUSATZ_FELDER = (
    "effects", "heal", "lifesteal_ratio", "self_damage", "add_absorbed_damage", "multi_hit",
    "bonus_if_self_hp_below_pct", "conditional_enemy_hp_below_pct", "outgoing_damage_penalty",
    "heal_if_self_hp_below_pct", "ignore_defense", "ignore_shield", "unblockable",
    "reduced_damage_if_player_hp_at_least",
)
# Logs und Zähler sagen nichts über die Wirkung aus.
UNWICHTIG = {
    "all_battle_log_entries", "all_battle_log_summaries", "recent_log_lines", "last_highlight_tone",
    "biggest_hit", "critical_hits", "effect_tag_counts", "effect_best_moments", "effect_event_history",
    "player1_card", "player2_card", "player_card", "bot_card", "battle_log_text", "last_special_attack",
}


def _gegner_mit(attacke: dict) -> dict:
    """Karte, deren einzige Spezialfähigkeit die gesuchte Attacke ist."""
    return {
        "name": "Testkarte", "hp": 140, "bild": "https://example.com/x.png",
        "attacks": [
            {"name": "Schlag", "damage": [10, 10], "is_standard_attack": True, "info": "."},
            attacke,
            {"name": "Reserve", "damage": [20, 20], "cooldown_turns": 5, "info": "."},
        ],
    }


def _lage(view, angreifer: int, verteidiger: int, attacke: dict) -> None:
    """Ausgangslage, in der jede Fähigkeit etwas zu tun findet."""
    view._set_hp_for(angreifer, 40)
    # So wenig, dass der Finisher (unter 15 HP) nach dem halbierten Treffer greift.
    # Kingpins Zermalmender Griff ist dagegen nur bei vielen HP anders.
    view._set_hp_for(verteidiger, 90 if attacke.get("reduced_damage_if_player_hp_at_least") else 35)
    view.absorbed_damage[angreifer] = 9
    # Für "eigene Abklingzeit zurücksetzen", "verlängern" und "kopieren"
    view._cooldowns_for(angreifer)[2] = 4
    view._cooldowns_for(verteidiger)[2] = 3
    view.last_special_attack[verteidiger] = {
        "attack_index": 2, "card_name": "x", "attack_name": "Reserve",
        "attack": {"name": "Reserve", "damage": [33, 33], "info": "."},
    }
    # Für "negative Effekte entfernen", "Heilung aus Blutung" und "Abwehr durchbrechen"
    view.special_lock_next_turn[verteidiger] = 0
    view.active_effects[angreifer].append({"type": "incoming_damage_bonus", "amount": 1, "turns": 9, "applier": verteidiger})
    view.active_effects[verteidiger].append({"type": "bleeding", "duration": 9, "damage": 6, "applier": 999})
    view.queue_incoming_modifier(verteidiger, percent=0.5, turns=1, source="Block")
    view.queue_incoming_modifier(verteidiger, percent=0.1, turns=1, source="Block")


async def _spiele(kampfart: str, attacke: dict, original: dict):
    karte, dummy = _gegner_mit(attacke), _gegner_mit({"name": "Leer", "damage": [0, 0], "cooldown_turns": 3, "info": "."})
    interaktion = make_interaction(SPIELER)
    interaktion.message.channel = None
    if kampfart == "1v1 Spieler":
        view = _neutralize_io(bot.BattleView(karte, dummy, SPIELER, GEGENSPIELER, None))
        _lage(view, SPIELER, GEGENSPIELER, original)
        await view.execute_attack(interaktion, 1)
    elif kampfart == "1v1 Bot":
        view = _neutralize_io(bot.BattleView(dummy, karte, SPIELER, 0, None))
        view.current_turn = 0
        view._choose_bot_attack_index = lambda _attacken: 1
        _lage(view, 0, SPIELER, original)
        await view.execute_bot_attack(interaktion.message)
    else:
        spieler_karte, gegner_karte = (karte, dummy) if kampfart == "Mission Spieler" else (dummy, karte)
        view = _neutralize_io(bot.MissionBattleView(spieler_karte, gegner_karte, SPIELER, 1, 4, mission_data={}))
        view._complete_wave = AsyncMock()
        if kampfart == "Mission Spieler":
            view._run_enemy_turns = AsyncMock()
            _lage(view, SPIELER, 0, original)
            await view.execute_attack(interaktion, 1)
        else:
            view._choose_enemy_attack_index = lambda *_args: 1
            _lage(view, 0, SPIELER, original)
            await view._enemy_turn(interaktion, None)
    return {k: v for k, v in view.serialize_session_payload().items() if k not in UNWICHTIG}


def _attacken_mit_wirkung():
    for karte in karten:
        for attacke in build_runtime_card(karte["name"], cards=karten)["attacks"]:
            if any(attacke.get(feld) for feld in ZUSATZ_FELDER):
                yield karte["name"], attacke


def _gegner_attacken_mit_wirkung():
    for getter in (
        mission_enemies.get_operation_broken_timeline_encounters,
        mission_enemies.get_operation_technischer_kollaps_encounters,
        mission_enemies.get_operation_gruener_terror_encounters,
        mission_enemies.get_operation_goldener_kaefig_encounters,
        mission_enemies.get_operation_hexenfeuer_encounters,
    ):
        for gegner in getter():
            for attacke in gegner["attacks"]:
                if any(attacke.get(feld) for feld in ZUSATZ_FELDER):
                    yield gegner["name"], attacke


class JedeFaehigkeitWirktTests(unittest.TestCase):
    def _pruefe(self, faelle, kampfarten) -> None:
        async def _alle():
            ergebnis = []
            with (
                patch.object(bot, "get_card_buffs", AsyncMock(return_value=[])),
                patch.object(bot.move_log, "merke_lage", lambda *_a: None),
                patch.object(bot.move_log, "schreibe_gemerkten_zug", AsyncMock()),
                patch.object(bot.move_log, "setze_ausgang", AsyncMock()),
                patch.object(bot, "_log_event_safe", AsyncMock()),
                patch.object(bot, "_safe_send_channel", AsyncMock(return_value=None)),
                # 0.0 = jede Chance trifft ein
                patch.object(random, "random", return_value=0.0),
            ):
                for name, attacke in faelle:
                    ohne = {k: v for k, v in attacke.items() if k not in ZUSATZ_FELDER}
                    if attacke.get("multi_hit"):
                        ohne["damage"] = [0, 0]  # sonst trifft der Ersatzwert zufällig gleich hart
                    for kampfart in kampfarten:
                        staende = []
                        for fassung in (attacke, ohne):
                            random.seed(7)
                            staende.append(await _spiele(kampfart, dict(fassung), attacke))
                        ergebnis.append((name, attacke["name"], kampfart, staende[0] != staende[1]))
            return ergebnis

        ergebnis = asyncio.run(_alle())
        self.assertGreater(len(ergebnis), 20)
        for name, attacke, kampfart, wirkt in ergebnis:
            with self.subTest(karte=name, attacke=attacke, kampfart=kampfart):
                self.assertTrue(wirkt, "Die Zusatzwirkung ändert nichts am Kampfstand")

    def test_heldenfaehigkeiten(self) -> None:
        self._pruefe(
            list(_attacken_mit_wirkung()),
            ("1v1 Spieler", "1v1 Bot", "Mission Spieler"),
        )

    def test_gegnerfaehigkeiten(self) -> None:
        self._pruefe(list(_gegner_attacken_mit_wirkung()), ("Mission Gegner",))


if __name__ == "__main__":
    unittest.main()
