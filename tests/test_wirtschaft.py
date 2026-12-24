"""Karten, Infinitydust und Verstärkungen: nichts doppelt, nichts über der Grenze, nichts verloren."""
from __future__ import annotations

import asyncio
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot
import game_ui_texts
import reward_spawn_config
from services import level_rewards, user_data
from tests.db_hilfe import MitEigenerDatenbank

SPIELER = 999_003_001
PROJEKT = Path(__file__).resolve().parent.parent


def _klick(user_id: int = SPIELER) -> MagicMock:
    interaction = MagicMock(name="interaction")
    interaction.user.id = user_id
    interaction.guild_id = 1
    interaction.channel_id = 2
    interaction.response.is_done = lambda: False
    for name in ("send_message", "defer", "edit_message"):
        setattr(interaction.response, name, AsyncMock())
    interaction.followup.send = AsyncMock()
    return interaction


class VerbessernTests(MitEigenerDatenbank):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()

        async def merke(interaction, **kwargs):
            embed = kwargs.get("embed")
            interaction.antworten.append(str(kwargs.get("content") or (embed.title if embed else "")))

        for ziel in ("bot.send_interaction_response", "bot.edit_interaction_message"):
            ersatz = patch(ziel, new=merke)
            ersatz.start()
            self.addCleanup(ersatz.stop)

    async def _verbessere(self, wahl: str, mal: int, karte: str = "Hulk") -> str:
        """Der letzte Klick eines schon länger offenen Menüs. Gibt die Antwort des Bots zurück."""
        daten = await bot.get_karte_by_name(karte)
        schritt, _rest = bot._fuse_resolve_stat_context(karte_data=daten, user_buffs=[], stat_choice=wahl)
        interaction = _klick()
        interaction.antworten = []
        await bot._apply_fuse_multi_upgrade_legacy(
            interaction=interaction, view=None, selected_card=karte, karte_data=daten,
            stat_choice=wahl, multiplier=mal,
            cost_per_step=bot.FUSE_MULTIPLIER_DUST_PER_STEP, base_step=schritt,
        )
        return interaction.antworten[-1]

    async def _bonus(self, karte: str = "Hulk") -> int:
        return sum(wert for _art, _nr, wert in await user_data.get_card_buffs(SPIELER, karte))

    async def test_offene_menues_koennen_die_grenze_nicht_ueberspringen(self) -> None:
        """Vorher rechnete jedes offene Menü mit dem Stand von damals: Leben ließ sich beliebig steigern."""
        await user_data.add_karte_amount(SPIELER, "Hulk", 1)
        await user_data.add_infinitydust(SPIELER, 5000)
        karte = await bot.get_karte_by_name("Hulk")
        schritt, rest = bot._fuse_resolve_stat_context(karte_data=karte, user_buffs=[], stat_choice="health_0")
        moeglich = rest // schritt
        self.assertGreater(moeglich, 0)

        antworten = [await self._verbessere("health_0", 1) for _ in range(moeglich + 3)]

        self.assertEqual(antworten.count("✅ Verstärkung erfolgreich!"), moeglich)
        self.assertEqual(antworten[-1], game_ui_texts.VERBESSERN_GRENZE)
        self.assertEqual(await self._bonus(), moeglich * schritt)
        self.assertLessEqual(int(karte["hp"]) + await self._bonus(), bot.FUSE_HP_CAP)
        self.assertEqual(
            await user_data.get_infinitydust(SPIELER), 5000 - moeglich * bot.FUSE_MULTIPLIER_DUST_PER_STEP
        )

    async def test_gleichzeitige_klicks_bleiben_unter_der_grenze(self) -> None:
        await user_data.add_karte_amount(SPIELER, "Hulk", 1)
        await user_data.add_infinitydust(SPIELER, 5000)
        karte = await bot.get_karte_by_name("Hulk")
        schritt, rest = bot._fuse_resolve_stat_context(karte_data=karte, user_buffs=[], stat_choice="health_0")
        await asyncio.gather(*(self._verbessere("health_0", 1) for _ in range(rest // schritt + 5)))
        self.assertLessEqual(int(karte["hp"]) + await self._bonus(), bot.FUSE_HP_CAP)
        gebucht = await self._bonus() // schritt
        self.assertEqual(
            await user_data.get_infinitydust(SPIELER), 5000 - gebucht * bot.FUSE_MULTIPLIER_DUST_PER_STEP
        )

    async def test_karte_die_man_nicht_mehr_hat(self) -> None:
        await user_data.add_infinitydust(SPIELER, 100)
        self.assertIn("nicht mehr", await self._verbessere("health_0", 1))
        self.assertEqual(await user_data.get_infinitydust(SPIELER), 100)

    async def test_unpassende_verstaerkung_wird_ausgeblendet_aber_nicht_geloescht(self) -> None:
        """Der Spieler hat dafür bezahlt. Nach einer Kartenänderung auf der Website war sie weg."""
        karten = [{"name": "Testkarte", "attacks": [
            {"name": "Betäuber", "damage": [10, 20], "effects": [{"type": "stun"}]},
            {"name": "Treffer", "damage": [10, 20]},
        ]}]
        with patch.object(user_data, "karten", karten):
            for art, nummer in (("damage", 1), ("damage", 2), ("health", 0)):
                await user_data.add_card_buff(SPIELER, "Testkarte", art, nummer, 5)
            sichtbar = await user_data.get_card_buffs(SPIELER, "Testkarte")
        self.assertEqual(sorted(sichtbar), [("damage", 2, 5), ("health", 0, 5)])
        gespeichert = await self.zeile("SELECT COUNT(*) AS n FROM user_card_buffs WHERE user_id = ?", SPIELER)
        self.assertEqual(gespeichert["n"], 3)


class KartenBuchenTests(MitEigenerDatenbank):
    async def test_dieselbe_karte_gleichzeitig_zaehlt_einmal(self) -> None:
        ergebnisse = await asyncio.gather(
            *(user_data.add_exact_card_variant_once(SPIELER, "Hulk") for _ in range(10))
        )
        self.assertEqual(ergebnisse.count(True), 1)
        self.assertEqual(dict(await user_data.get_user_karten(SPIELER)), {"Hulk": 1})

    async def test_doppelte_karte_wird_zu_staub(self) -> None:
        self.assertTrue(await user_data.check_and_add_karte(SPIELER, {"name": "Hulk"}))
        self.assertFalse(await user_data.check_and_add_karte(SPIELER, {"name": "Hulk"}))
        self.assertEqual(await user_data.get_infinitydust(SPIELER), 1)

    async def test_eine_verlorene_karte_kann_man_wieder_bekommen(self) -> None:
        await self.schreibe(
            "INSERT INTO user_karten (user_id, karten_name, anzahl) VALUES (?, 'Hulk', 0)", SPIELER
        )
        self.assertTrue(await user_data.add_exact_card_variant_once(SPIELER, "Hulk"))
        self.assertEqual(dict(await user_data.get_user_karten(SPIELER)), {"Hulk": 1})


class NutzerLoeschenTests(MitEigenerDatenbank):
    async def test_loeschen_laesst_nichts_zurueck_ausser_der_einladungssperre(self) -> None:
        await user_data.add_karte_amount(SPIELER, "Hulk", 1)
        await user_data.add_infinitydust(SPIELER, 7)
        await self.schreibe(
            "INSERT INTO user_designs (user_id, karten_name, design, quelle, freigeschaltet_am) "
            "VALUES (?, 'Loki', 2, 'level', 'x')", SPIELER
        )
        await level_rewards.rueckfrage_anlegen(1, SPIELER, 10, 5, level_rewards.GRUND_ROLLE_VERLOREN)
        await self.schreibe("INSERT INTO invite_stats (user_id, completed_invites) VALUES (?, 3)", SPIELER)
        await user_data.delete_user_data(SPIELER)
        for tabelle, spalte in user_data.USER_DATA_TABLES:
            with self.subTest(tabelle=tabelle):
                rest = await self.zeile(f"SELECT COUNT(*) AS n FROM {tabelle} WHERE {spalte} = ?", SPIELER)  # noqa: S608
                self.assertEqual(rest["n"], 0)

    def test_bot_und_website_loeschen_dieselben_tabellen(self) -> None:
        text = (PROJEKT / "web" / "app" / "actions.py").read_text(encoding="utf-8")
        block = text[text.index("_USER_TABLES = ("):]
        block = block[: block.index("\n)")]
        website = set(re.findall(r'\("(\w+)", "(\w+)"\)', block))
        self.assertEqual(website, set(user_data.USER_DATA_TABLES))


class LevelRueckfragenTests(MitEigenerDatenbank):
    """Jemand verliert Level-Rollen, und Basti wird gefragt, ob die Belohnungen weg sollen."""

    async def _stufe_erreicht(self, stufe: int) -> None:
        await level_rewards.vergebe(SPIELER, level_rewards.belohnungen_bis(stufe), level_rewards.QUELLE_LEVEL)

    async def _designs(self) -> set[str]:
        return await level_rewards.vergebene_schluessel(SPIELER)

    async def test_entziehen_nimmt_nichts_was_der_person_wieder_zusteht(self) -> None:
        await self._stufe_erreicht(35)
        frage = await level_rewards.rueckfrage_anlegen(1, SPIELER, 35, 0, level_rewards.GRUND_SERVER_VERLASSEN)
        # Die Person kommt zurück und hat bis zur Antwort schon wieder Level 20.
        geklappt, anzahl = await level_rewards.rueckfrage_entscheiden(frage, False, aktuelle_stufe=20)
        self.assertTrue(geklappt)
        self.assertEqual(anzahl, len(level_rewards.belohnungen_zwischen(35, 20)))
        bleiben = {f.schluessel for f in level_rewards.belohnungen_bis(20)}
        self.assertEqual(await self._designs(), bleiben)

    async def test_wieder_ganz_oben_erledigt_die_frage(self) -> None:
        await self._stufe_erreicht(20)
        await level_rewards.rueckfrage_anlegen(1, SPIELER, 20, 5, level_rewards.GRUND_ROLLE_VERLOREN)
        await level_rewards.rueckfrage_anpassen(1, SPIELER, 15)
        self.assertEqual((await level_rewards.offene_rueckfrage(1, SPIELER))["auf_stufe"], 15)
        await level_rewards.rueckfrage_anpassen(1, SPIELER, 20)
        self.assertIsNone(await level_rewards.offene_rueckfrage(1, SPIELER))

    async def test_nur_eine_offene_frage_je_person(self) -> None:
        nummern = await asyncio.gather(*(
            level_rewards.rueckfrage_anlegen(1, SPIELER, 20, ziel, level_rewards.GRUND_ROLLE_VERLOREN)
            for ziel in (15, 10, 5, 0)
        ))
        self.assertEqual(sum(1 for nummer in nummern if nummer), 1)
        offen = await level_rewards.offene_rueckfragen(1)
        self.assertEqual([(f["von_stufe"], f["auf_stufe"]) for f in offen], [(20, 0)])

    async def test_nur_die_erste_antwort_zaehlt(self) -> None:
        await self._stufe_erreicht(5)
        frage = await level_rewards.rueckfrage_anlegen(1, SPIELER, 5, 0, level_rewards.GRUND_ROLLE_VERLOREN)
        ergebnisse = await asyncio.gather(
            level_rewards.rueckfrage_entscheiden(frage, True),
            level_rewards.rueckfrage_entscheiden(frage, False),
        )
        self.assertEqual([geklappt for geklappt, _anzahl in ergebnisse].count(True), 1)


class ZiehungsgewichtTests(unittest.TestCase):
    def test_gewicht_null_schliesst_eine_seltenheit_wirklich_aus(self) -> None:
        """Vorher wurde aus der eingetragenen 0 stillschweigend wieder 1."""
        karte = {"name": "Hulk", "seltenheit": "Selten"}
        with patch.dict(reward_spawn_config.CONTEXT_RARITY_WEIGHTS, {"test_kontext": {"Selten": 0.0}}):
            self.assertEqual(reward_spawn_config.card_effective_weight("test_kontext", karte), 0.0)


if __name__ == "__main__":
    unittest.main()
