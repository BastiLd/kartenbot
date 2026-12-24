import copy
import unittest

from karten import karten
from mission_enemies import all_mission_enemies
from services.card_validation import (
    ALLOWED_EFFECT_TYPES,
    EFFECT_FIELDS,
    MISSION_EFFECT_TYPES,
    normalize_rarity_key,
    validate_cards,
    validate_mission_enemies,
)


def _make_valid_card() -> dict:
    return {
        "name": "Test Hero",
        "beschreibung": "Testbeschreibung.",
        "bild": "https://example.com/test-hero.png",
        "seltenheit": "Legendary",
        "hp": 140,
        "attacks": [
            {
                "name": "Testschlag",
                "damage": [10, 20],
                "info": "Ein sauberer Testangriff.",
                "effects": [{"type": "damage_boost", "target": "self", "amount": 5, "uses": 1, "chance": 1.0}],
            }
        ],
    }


class BrokenCardTests(unittest.TestCase):
    """Fehler, die im Kampf still untergehen: Die Fähigkeit wirkt nicht, und niemand merkt warum."""

    KAPUTT = {
        "Tippfehler im Feldnamen": {"cooldown_turn": 5},
        "damage_reduction ohne percent": {"effects": [{"type": "damage_reduction", "target": "self", "turns": 2}]},
        "damage_reduction mit 40 statt 0.4": {
            "effects": [{"type": "damage_reduction", "target": "self", "percent": 40, "turns": 2}]},
        "damage_reduction_flat ohne amount": {"effects": [{"type": "damage_reduction_flat", "target": "self", "turns": 1}]},
        "heal ohne amount": {"effects": [{"type": "heal", "target": "self"}]},
        "special_lock mit Text": {"effects": [{"type": "special_lock", "target": "enemy", "turns": "x"}]},
        "blind ohne miss_chance": {"effects": [{"type": "blind", "target": "enemy"}]},
        "blind mit altem Feldnamen": {
            "effects": [{"type": "blind", "target": "enemy", "miss_chance": 0.5, "chance_value": 0.5}]},
        "Nachteil ohne Dauer": {"outgoing_damage_penalty": {"amount": 5}},
        "heal_chance 50 statt 0.5": {"heal": [1, 2], "heal_chance": 50},
        "Abklingzeit-Regel mit Text": {"cooldown_overrides_by_final_damage": [{"threshold": "a"}]},
        "Bedingung ohne Schaden": {"conditional_enemy_hp_below_pct": 0.5},
        "zwei Standardangriffe": {"is_standard_attack": True},
        "Grenze 20 statt 0.2": {"conditional_self_hp_below_pct": 20},
        "mehr sichere Treffer als Treffer": {
            "multi_hit": {"hits": 2, "hit_chance": 0.5, "per_hit_damage": [1, 2], "guaranteed_hits": 9}},
        "Effekt nur für Missionsgegner": {"effects": [{"type": "cooldown_freeze", "target": "enemy", "turns": 1}]},
    }

    def _karte(self, **zweite) -> dict:
        karte = _make_valid_card()
        karte["attacks"][0]["is_standard_attack"] = True
        karte["attacks"].append({"name": "Zweite", "damage": [5, 10], "info": "Test.", **zweite})
        return karte

    def test_ohne_fehler_keine_meldung(self) -> None:
        self.assertEqual(validate_cards([self._karte()]), [])

    def test_kaputte_karten_fallen_auf(self) -> None:
        for name, felder in self.KAPUTT.items():
            with self.subTest(name):
                self.assertNotEqual(validate_cards([self._karte(**felder)]), [])

    def test_fuenfte_attacke_waere_nie_benutzbar(self) -> None:
        karte = self._karte()
        karte["attacks"] += [{"name": f"Extra {i}", "damage": [1, 2], "info": "Test."} for i in range(3)]
        self.assertIn("5 Attacken", " ".join(validate_cards([karte])))

    def test_missionsgegner_sind_in_ordnung(self) -> None:
        gegner = all_mission_enemies()
        self.assertEqual(len(gegner), 20)
        self.assertEqual(validate_mission_enemies(gegner), [])

    def test_jeder_effekt_hat_eine_feldliste(self) -> None:
        self.assertEqual(ALLOWED_EFFECT_TYPES | MISSION_EFFECT_TYPES, set(EFFECT_FIELDS))


class CardValidationTests(unittest.TestCase):
    def test_real_card_data_validates_cleanly(self) -> None:
        self.assertEqual(validate_cards(karten), [])

    def test_rarity_aliases_match_existing_bot_logic(self) -> None:
        self.assertEqual(normalize_rarity_key("Gewöhnlich"), "common")
        self.assertEqual(normalize_rarity_key("Legendary"), "legendary")

    def test_duplicate_card_names_fail_case_insensitive(self) -> None:
        cards = [_make_valid_card(), copy.deepcopy(_make_valid_card())]
        cards[1]["name"] = "test hero"
        issues = validate_cards(cards)
        self.assertTrue(any("doppelter Kartenname" in issue for issue in issues))

    def test_duplicate_attack_names_fail_case_insensitive(self) -> None:
        card = _make_valid_card()
        attack_copy = copy.deepcopy(card["attacks"][0])
        attack_copy["name"] = "testschlag"
        card["attacks"].append(attack_copy)
        issues = validate_cards([card])
        self.assertTrue(any("doppelter Attackenname" in issue for issue in issues))

    def test_missing_required_card_field_fails(self) -> None:
        card = _make_valid_card()
        del card["beschreibung"]
        issues = validate_cards([card])
        self.assertIn("1: fehlt beschreibung", issues)

    def test_unknown_rarity_fails(self) -> None:
        card = _make_valid_card()
        card["seltenheit"] = "Mythic"
        issues = validate_cards([card])
        self.assertTrue(any("ungueltige seltenheit" in issue for issue in issues))

    def test_unknown_effect_type_fails(self) -> None:
        card = _make_valid_card()
        card["attacks"][0]["effects"] = [{"type": "teleport"}]
        issues = validate_cards([card])
        self.assertTrue(any("unbekannter effect type" in issue for issue in issues))

    def test_invalid_damage_shape_fails(self) -> None:
        card = _make_valid_card()
        card["attacks"][0]["damage"] = [20, 10]
        issues = validate_cards([card])
        self.assertTrue(any("damage range ist ungueltig" in issue for issue in issues))

    def test_invalid_multi_hit_shape_fails(self) -> None:
        card = _make_valid_card()
        card["attacks"][0]["multi_hit"] = {"hits": 0, "hit_chance": 1.2, "per_hit_damage": [10]}
        issues = validate_cards([card])
        self.assertTrue(any("multi_hit.hits" in issue for issue in issues))
        self.assertTrue(any("multi_hit.hit_chance" in issue for issue in issues))
        self.assertTrue(any("multi_hit.per_hit_damage" in issue for issue in issues))

    # --- Alternative Designs (bild_2, bild_3) --------------------------------

    def test_design_images_are_optional(self) -> None:
        card = _make_valid_card()
        self.assertEqual(validate_cards([card]), [])
        card["bild_2"] = ""
        card["bild_3"] = "   "
        self.assertEqual(validate_cards([card]), [])

    def test_valid_design_images_pass(self) -> None:
        card = _make_valid_card()
        card["bild_2"] = "https://i.imgur.com/abc.png"
        self.assertEqual(validate_cards([card]), [])
        card["bild_3"] = "http://i.imgur.com/def.png"
        self.assertEqual(validate_cards([card]), [])

    def test_design_image_without_http_fails(self) -> None:
        card = _make_valid_card()
        card["bild_2"] = "i.imgur.com/abc.png"
        self.assertIn("1: bild_2 ist ungueltig", validate_cards([card]))

    def test_design_image_too_long_fails(self) -> None:
        card = _make_valid_card()
        card["bild_2"] = "https://i.imgur.com/" + "a" * 500
        issues = validate_cards([card])
        self.assertTrue(any("bild_2 ist zu lang" in issue for issue in issues))

    def test_design_image_must_be_text(self) -> None:
        card = _make_valid_card()
        card["bild_2"] = 42
        self.assertIn("1: bild_2 ist kein Text", validate_cards([card]))

    def test_design_3_without_design_2_fails(self) -> None:
        card = _make_valid_card()
        card["bild_3"] = "https://i.imgur.com/def.png"
        issues = validate_cards([card])
        self.assertTrue(any("bild_3 ohne bild_2" in issue for issue in issues))
        card["bild_2"] = ""
        issues = validate_cards([card])
        self.assertTrue(any("bild_3 ohne bild_2" in issue for issue in issues))
