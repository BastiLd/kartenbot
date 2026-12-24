"""Admin-Befehle: ehrliche Rückmeldung, nichts zu lang für Discord, Rechte nur auf eigenen Servern."""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot
from botcommands.admin_commands import register_admin_commands
from botcore import command_api
from botcore.messages import join_lines_within
from services import user_data
from services.guild_settings import set_message_visibility
from tests.db_hilfe import MitEigenerDatenbank

ADMIN = 10
ZIEL = 20
SERVER = 1
PROJEKT = Path(__file__).resolve().parent.parent


def _interaction(user_id: int = ADMIN, *, guild_owner: int = 0) -> MagicMock:
    it = MagicMock(name="interaction")
    it.user.id = user_id
    it.user.mention = f"<@{user_id}>"
    it.user.display_name = "Admin"
    it.guild.id = it.guild_id = SERVER
    it.guild.owner_id = guild_owner
    it.guild.get_member = lambda uid: SimpleNamespace(id=uid, mention=f"<@{uid}>", display_name=f"Nutzer {uid}")
    it.channel_id = 2
    it.channel.parent_id = None
    it.response.is_done = lambda: True
    for name in ("send_message", "defer", "edit_message", "send_modal"):
        setattr(it.response, name, AsyncMock())
    it.followup.send = AsyncMock()
    return it


def _texte(it) -> list[str]:
    zeilen = []
    for aufruf in it.followup.send.await_args_list + it.response.send_message.await_args_list:
        zeilen.append(str(aufruf.args[0] if aufruf.args else aufruf.kwargs.get("content") or ""))
        if embed := aufruf.kwargs.get("embed"):
            zeilen.append(f"{embed.title}\n{embed.description}")
    return zeilen


class _Antwort:
    """Ersatz für eine Auswahl-Ansicht, in der der Admin sofort etwas gewählt hat."""

    def __init__(self, wert):
        self.value = wert

    def __call__(self, *_args, **_kwargs):
        return self

    async def wait(self):
        return False

    def bind_message(self, _nachricht):
        return None

    def content_text(self):
        return ""

    _content = _summary_embed = content_text


def _befehle(**ersatz) -> dict:
    """Die Admin-Befehle mit ausgetauschten Auswahl-Ansichten."""

    async def ja(*_args, **_kwargs):
        return True

    werte = {"is_channel_allowed": ja, "is_admin": ja, **ersatz}
    api = SimpleNamespace(**{
        name: werte.get(name, getattr(bot, name)) for name in _verwendete_namen("admin_commands.py") | werte.keys()
    })
    baum = MagicMock()
    baum.tree.command = lambda **_kw: (lambda funktion: funktion)
    with patch("botcommands.admin_commands.app_commands.Group") as gruppe, patch(
        "botcommands.admin_commands.app_commands.choices", lambda **_kw: (lambda f: f)
    ), patch("botcommands.admin_commands.app_commands.describe", lambda **_kw: (lambda f: f)), patch(
        "botcommands.admin_commands.app_commands.default_permissions", lambda **_kw: (lambda f: f)
    ), patch("botcommands.admin_commands.app_commands.guild_only", lambda: (lambda f: _mit_vorschlaegen(f))):
        gruppe.return_value.command = lambda **_kw: (lambda funktion: funktion)
        return register_admin_commands(baum, api)


def _mit_vorschlaegen(funktion):
    funktion.autocomplete = lambda _name: (lambda f: f)
    return funktion


def _verwendete_namen(datei: str) -> set[str]:
    text = (PROJEKT / "botcommands" / datei).read_text(encoding="utf-8-sig")
    return set(re.findall(r"\bmodule\.([A-Za-z_]\w*)", text))


class LangeListenTests(unittest.TestCase):
    def test_kurze_listen_bleiben_unveraendert(self) -> None:
        self.assertEqual(join_lines_within(["a", "b"], 10), "a\nb")

    def test_zu_lange_listen_nennen_den_rest(self) -> None:
        zeilen = [f"Nutzer {i:03d} hat etwas bekommen" for i in range(300)]
        text = join_lines_within(zeilen, 1000)
        self.assertLessEqual(len(text), 1000)
        gezeigt = text.count("Nutzer ")
        self.assertTrue(text.endswith(f"… und {300 - gezeigt} weitere Zeilen"))

    def test_eine_einzige_riesige_zeile(self) -> None:
        self.assertLessEqual(len(join_lines_within(["x" * 5000], 1000)), 1000)


class KartenVergabeTests(MitEigenerDatenbank):
    async def test_viele_empfaenger_passen_in_eine_discord_nachricht(self) -> None:
        """Vorher lehnte Discord das Ergebnis ab (Feld über 1024 Zeichen), der Admin sah gar nichts."""
        namen = [karte["name"] for karte in bot.karten[:25]]
        gesendet: list[discord.Embed] = []

        async def sende(_it, _key, *, embed=None, **_kw):
            gesendet.append(embed)

        befehle = _befehle(
            _send_with_visibility=sende,
            SingleMultiModeView=_Antwort("multi"),
            DustMultiUserSelectView=_Antwort([str(1000 + i) for i in range(25)]),
            MultiCardSelectView=_Antwort(namen),
            GiveCardConfirmView=_Antwort(True),
        )
        await befehle["give"](_interaction(), "multi")
        embed = gesendet[-1]
        self.assertLessEqual(len(embed.description), 4096)
        self.assertTrue(all(len(feld.value) <= 1024 for feld in embed.fields))
        self.assertIn("weitere Zeilen", embed.description)
        self.assertEqual(len(await user_data.get_user_karten(1024)), 25)

    async def test_gruppe_geben_zaehlt_nur_neue_karten(self) -> None:
        gruppen = bot._cards_by_rarity_group()
        gruppe = min(gruppen, key=lambda key: len(gruppen[key]))
        namen = [karte["name"] for karte in gruppen[gruppe]]
        await user_data.add_karte_amount(ZIEL, namen[0], 1)
        it = _interaction()
        await _befehle(
            GiveOpActionView=_Antwort("group_give"), AdminUserSelectView=_Antwort(str(ZIEL)),
            GiveOpRaritySelectView=_Antwort(gruppe),
        )["give_op"](it)
        self.assertIn(f"{len(namen) - 1} neue Karte(n)", _texte(it)[-1])
        self.assertTrue(all(menge == 1 for _name, menge in await user_data.get_user_karten(ZIEL)))

    async def _gruppe_entfernen(self, antwort: bool | None):
        gruppen = bot._cards_by_rarity_group()
        gruppe = min(gruppen, key=lambda key: len(gruppen[key]))
        name = gruppen[gruppe][0]["name"]
        await user_data.add_karte_amount(ZIEL, name, 2)
        it = _interaction()
        await _befehle(
            GiveOpActionView=_Antwort("group_remove"), AdminUserSelectView=_Antwort(str(ZIEL)),
            GiveOpRaritySelectView=_Antwort(gruppe), GiveConfirmView=_Antwort(antwort),
        )["give_op"](it)
        return dict(await user_data.get_user_karten(ZIEL))[name], _texte(it)

    async def test_gruppe_entfernen_fragt_vorher_und_zaehlt_ehrlich(self) -> None:
        menge, texte = await self._gruppe_entfernen(True)
        self.assertEqual(menge, 1)
        self.assertIn("1 Karte(n)", texte[-1])
        self.assertTrue(any("entfernen (je 1x)?" in text for text in texte))

    async def test_gruppe_entfernen_vergisst_die_styles_nicht(self) -> None:
        """Im Besitz steht „Standard_Iron-Man“, in der Gruppe nur „Iron-Man“."""
        for name in ("Alpha_Iron-Man", "Standard_Iron-Man"):
            await user_data.add_karte_amount(ZIEL, name, 1)
        gruppe = next(key for key, karten in bot._cards_by_rarity_group().items()
                      if any(karte["name"] == "Iron-Man" for karte in karten))
        it = _interaction()
        await _befehle(
            GiveOpActionView=_Antwort("group_remove"), AdminUserSelectView=_Antwort(str(ZIEL)),
            GiveOpRaritySelectView=_Antwort(gruppe), GiveConfirmView=_Antwort(True),
        )["give_op"](it)
        self.assertEqual(await user_data.get_user_karten(ZIEL), [])
        self.assertIn("2 Karte(n)", _texte(it)[-1])

    async def test_gruppe_entfernen_abgebrochen(self) -> None:
        menge, _texte_liste = await self._gruppe_entfernen(False)
        self.assertEqual(menge, 2)


class PanelTests(MitEigenerDatenbank):
    async def _entziehen(self, karte: str, variante: str | None = None) -> str:
        gesendet: list[str] = []

        async def sende(_it, _key, *, content=None, **_kw):
            gesendet.append(str(content))

        with patch("bot.require_owner_or_dev", AsyncMock(return_value=True)), patch(
            "bot.is_channel_allowed", AsyncMock(return_value=True)
        ), patch("bot._select_user", AsyncMock(return_value=(ZIEL, "Ziel"))), patch(
            "bot._select_card", AsyncMock(return_value=karte)
        ), patch("bot._select_number", AsyncMock(return_value=1)), patch(
            "bot._send_with_visibility", new=sende
        ), patch("bot._send_ephemeral", AsyncMock()), patch("bot.CardVariantSelectView", _Antwort(variante)):
            await bot.handle_dev_action(_interaction(), ADMIN, "revoke_card")
        return gesendet[-1]

    async def test_karte_entziehen_trifft_den_vorhandenen_style(self) -> None:
        """Vorher wurde „Iron-Man“ abgezogen, der Spieler hatte aber „Alpha_Iron-Man“."""
        await user_data.add_karte_amount(ZIEL, "Alpha_Iron-Man", 1)
        self.assertIn("Alpha_Iron-Man bei Ziel: 0", await self._entziehen("Iron-Man"))
        self.assertEqual(await user_data.get_user_karten(ZIEL), [])

    async def test_bei_mehreren_styles_wird_gefragt(self) -> None:
        for name in ("Alpha_Iron-Man", "Standard_Iron-Man"):
            await user_data.add_karte_amount(ZIEL, name, 1)
        await self._entziehen("Iron-Man", "Standard_Iron-Man")
        self.assertEqual(dict(await user_data.get_user_karten(ZIEL)), {"Alpha_Iron-Man": 1})

    async def test_karte_die_der_spieler_nicht_hat(self) -> None:
        self.assertIn("nicht", await self._entziehen("Hulk"))

    async def test_kanal_entfernen_antwortet_noch(self) -> None:
        """Im Panel und als Befehl. Danach ist der Kanal gesperrt, der übliche Weg würde schweigen."""
        wege = {
            "Panel": lambda it: bot.send_configure_remove(it, visibility_key="cmd:konfigurieren entfernen"),
            "Befehl": _befehle(is_config_admin=AsyncMock(return_value=True))["configure_remove"],
        }
        for name, entferne in wege.items():
            with self.subTest(name):
                await self.schreibe("INSERT INTO guild_allowed_channels (guild_id, channel_id) VALUES (?, 2)", SERVER)
                it = _interaction()
                await entferne(it)
                self.assertIn("kein Bot-Kanal mehr", _texte(it)[-1])
                self.assertIsNone(await self.zeile("SELECT 1 FROM guild_allowed_channels"))

    async def test_suche_im_panel(self) -> None:
        """Das Panel hat über 25 Aktionen, die alte Suche lehnte deshalb jede Suche ab."""
        self.assertGreater(len(bot.DEV_ACTION_OPTIONS), 25)
        fenster = bot.DevSearchModal(ADMIN)
        fenster.term._value = "dust"
        with patch("bot._edit_panel_message", AsyncMock()) as zeigen:
            await fenster.on_submit(_interaction())
        view = zeigen.await_args.kwargs["view"]
        self.addCleanup(view.stop)
        auswahl = next(teil for teil in view.children if isinstance(teil, bot.DevActionSelect))
        treffer = [option.label.lower() + option.value for option in auswahl.options]
        self.assertTrue(treffer and all("dust" in text for text in treffer))


class SichtbarkeitTests(MitEigenerDatenbank):
    async def _ephemeral(self) -> bool:
        it = _interaction()
        with patch("bot._interaction_channel_allowed", AsyncMock(return_value=True)), patch(
            "bot.is_admin", AsyncMock(return_value=True)
        ), patch("bot.send_interaction_response", AsyncMock()) as senden:
            await bot._send_panel_message(it, "cmd:karte-geben", content="x")
        return bool(senden.await_args.kwargs.get("ephemeral"))

    async def test_ausdruecklich_privat_gilt_auch_fuer_admins(self) -> None:
        self.assertFalse(await self._ephemeral(), "ohne Einstellung bleibt es öffentlich wie bisher")
        await set_message_visibility(SERVER, "cmd:karte-geben", bot.VISIBILITY_PRIVATE)
        self.assertTrue(await self._ephemeral())
        await set_message_visibility(SERVER, "cmd:karte-geben", bot.VISIBILITY_PUBLIC)
        self.assertFalse(await self._ephemeral())


class RechteTests(unittest.IsolatedAsyncioTestCase):
    async def test_fremder_serverbesitzer_ist_kein_admin(self) -> None:
        """Karten und Dust gelten auf allen Servern gemeinsam."""
        besitzer = _interaction(ADMIN, guild_owner=ADMIN)
        with patch("bot.TRUSTED_GUILD_IDS", frozenset()):
            self.assertTrue(await bot.is_admin(besitzer))
        with patch("bot.TRUSTED_GUILD_IDS", frozenset({SERVER + 1})):
            self.assertFalse(await bot.is_admin(besitzer))
        with patch("bot.TRUSTED_GUILD_IDS", frozenset({SERVER})):
            self.assertTrue(await bot.is_admin(besitzer))

    async def test_liste_vertraegt_kommas_leerzeichen_und_unsinn(self) -> None:
        self.assertEqual(bot._parse_id_list(" 12, 34;56\n abc "), frozenset({12, 34, 56}))
        self.assertEqual(bot._parse_id_list(None), frozenset())


class VollstaendigkeitTests(unittest.TestCase):
    def test_jeder_benutzte_name_steht_in_der_freigabeliste(self) -> None:
        """Fehlt einer, stürzt der Befehl erst beim Klick ab, nicht beim Start."""
        text = Path(command_api.__file__).read_text(encoding="utf-8-sig")
        frei = {k.value for k in ast.walk(ast.parse(text)) if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        for datei in ("admin_commands.py", "player_commands.py", "gameplay_commands.py"):
            with self.subTest(datei=datei):
                self.assertEqual(_verwendete_namen(datei) - frei, set())

    def test_keine_zerschossenen_umlaute_im_sichtbaren_text(self) -> None:
        muster = re.compile(r"[A-Za-zÄÖÜäöüß]\?[a-zäöüß]")
        funde = []
        for datei in ("bot.py", "game_ui_texts.py", *(f"botcommands/{p.name}" for p in (PROJEKT / "botcommands").glob("*.py"))):
            for knoten in ast.walk(ast.parse((PROJEKT / datei).read_text(encoding="utf-8-sig"))):
                if isinstance(knoten, ast.Constant) and isinstance(knoten.value, str):
                    if muster.search(re.sub(r"https?://\S+", "", knoten.value)):
                        funde.append(f"{datei}:{knoten.lineno}: {knoten.value[:60]!r}")
        self.assertEqual(funde, [])


if __name__ == "__main__":
    unittest.main()
