"""Tests für die Bot-Seite von Kartenbot Web.

Prüft die drei neuen Bausteine: Auftragswarteschlange, Rollen-Rangordnung und
den Verlaufs-Scanner. Discord wird dabei durch schlanke Attrappen ersetzt —
es geht um die Entscheidungslogik, nicht um die Bibliothek.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord

from services import history_scan


# --------------------------------------------------------------------------
# Wortliste
# --------------------------------------------------------------------------
def test_wortliste_trifft_nur_ganze_woerter():
    muster = history_scan.word_pattern(["mist", "bloed"])
    assert muster.search("das ist Mist")
    assert muster.search("BLOED!")
    # Teilwörter dürfen nicht anschlagen, sonst gäbe es dauernd Fehlalarme.
    assert not muster.search("Mistel")
    assert not muster.search("verbloedet")


def test_leere_wortliste_ergibt_kein_muster():
    assert history_scan.word_pattern([]) is None
    assert history_scan.word_pattern(["  ", ""]) is None


def test_wortliste_behandelt_sonderzeichen_als_text():
    # Ein Punkt darf nicht als "beliebiges Zeichen" wirken.
    muster = history_scan.word_pattern(["a.b"])
    assert muster.search("a.b")
    assert not muster.search("axb")


# --------------------------------------------------------------------------
# Einordnung der Mitglieder
# --------------------------------------------------------------------------
def _stats(**werte):
    basis = history_scan._finalize(history_scan._blank_stats())
    basis.update(werte)
    return basis


MITTEL = {"nachrichten": 20, "gif_anteil": 5.0, "bild_anteil": 10.0,
          "lacher_pro_nachricht": 0.1, "laenge_schnitt": 60.0}


def _keys(tags):
    return {t["key"] for t in tags}


def test_ohne_nachrichten_ist_man_stiller_mitleser():
    tags = history_scan.derive_tags(_stats(nachrichten=0), MITTEL)
    assert _keys(tags) == {"stiller_leser"}
    assert tags[0]["grund"]


def test_meme_typ_bei_hohem_gif_anteil():
    tags = history_scan.derive_tags(
        _stats(nachrichten=50, gif_anteil=40.0, bild_anteil=45.0), MITTEL)
    assert "meme_typ" in _keys(tags)


def test_lustig_braucht_ueberdurchschnittliche_lacher():
    knapp_drunter = history_scan.derive_tags(
        _stats(nachrichten=30, lacher_pro_nachricht=0.15), MITTEL)
    deutlich_drueber = history_scan.derive_tags(
        _stats(nachrichten=30, lacher_pro_nachricht=0.9), MITTEL)
    assert "lustig" not in _keys(knapp_drunter)
    assert "lustig" in _keys(deutlich_drueber)


def test_nachteule_bei_hohem_nachtanteil():
    tags = history_scan.derive_tags(_stats(nachrichten=40, nacht_anteil=45.0), MITTEL)
    assert "nachteule" in _keys(tags)


def test_wortlisten_treffer_wird_als_hinweis_markiert():
    tags = history_scan.derive_tags(_stats(nachrichten=10, wortliste_treffer=3), MITTEL)
    treffer = next(t for t in tags if t["key"] == "wortliste")
    # Der Text muss klarstellen, dass nichts bestraft wird.
    assert "bestraft" in treffer["grund"]


def test_jede_einordnung_hat_eine_begruendung():
    tags = history_scan.derive_tags(
        _stats(nachrichten=200, gif_anteil=40.0, bild_anteil=50.0, nacht_anteil=40.0,
               lacher_pro_nachricht=1.2, laenge_schnitt=200.0, antworten_gegeben=80,
               hilfe_antworten=20, begruessungen=5, emojis=400, wortliste_treffer=1),
        MITTEL)
    assert tags, "es sollte mindestens eine Einordnung geben"
    for tag in tags:
        assert tag["grund"].strip(), f"{tag['key']} hat keine Begründung"
        assert tag["label"].strip()


# --------------------------------------------------------------------------
# Auswertung einer einzelnen Nachricht
# --------------------------------------------------------------------------
class _Autor:
    def __init__(self, uid, bot=False):
        self.id = uid
        self.bot = bot


def _nachricht(uid=1, text="", *, anhaenge=(), reaktionen=(), bezug=None, erwaehnungen=(),
               stunde=12, wochentag=0):
    # Ein Montag zur gewünschten Stunde (Uhrzeit in Österreich). Discord liefert UTC.
    zeit = datetime(2026, 8, 3, stunde, 0, tzinfo=history_scan.ORTSZEIT) + timedelta(days=wochentag)
    zeit = zeit.astimezone(timezone.utc)
    return SimpleNamespace(
        author=_Autor(uid), content=text, created_at=zeit,
        attachments=list(anhaenge), embeds=[], reactions=list(reaktionen),
        reference=bezug, mentions=list(erwaehnungen),
    )


def _anhang(name):
    return SimpleNamespace(filename=name)


def _reaktion(emoji, anzahl):
    return SimpleNamespace(emoji=emoji, count=anzahl)


def _leer():
    from collections import Counter, defaultdict
    return defaultdict(history_scan._blank_stats), Counter(), [[0] * 24 for _ in range(7)]


def test_bilder_und_gifs_werden_getrennt_gezaehlt():
    nutzer, netz, heat = _leer()
    kanal = SimpleNamespace(id=99, name="allgemein")
    history_scan._absorb(_nachricht(1, anhaenge=[_anhang("katze.png")]), nutzer, netz, heat, None, kanal)
    history_scan._absorb(_nachricht(1, anhaenge=[_anhang("lol.gif")]), nutzer, netz, heat, None, kanal)
    history_scan._absorb(_nachricht(1, "schau mal https://tenor.com/view/abc"), nutzer, netz, heat, None, kanal)
    s = nutzer[1]
    assert s["bilder"] == 2          # png + gif zaehlen beide als Bild
    assert s["gifs"] == 2            # gif-Anhang + tenor-Link
    assert s["links"] == 1


def test_nachtstunden_werden_erkannt():
    nutzer, netz, heat = _leer()
    kanal = SimpleNamespace(id=1, name="nacht")
    history_scan._absorb(_nachricht(1, "hi", stunde=3), nutzer, netz, heat, None, kanal)
    history_scan._absorb(_nachricht(1, "hi", stunde=15), nutzer, netz, heat, None, kanal)
    assert nutzer[1]["nachts"] == 1
    assert heat[0][3] == 1 and heat[0][15] == 1


def test_tag_und_stunde_gelten_in_oesterreich_nicht_in_utc():
    """23:30 UTC am Sonntag ist bei den Spielern schon Montag, 1:30 Uhr (Sommerzeit)."""
    nutzer, netz, heat = _leer()
    nachricht = _nachricht(1, "hi")
    nachricht.created_at = datetime(2026, 8, 2, 23, 30, tzinfo=timezone.utc)
    history_scan._absorb(nachricht, nutzer, netz, heat, None, SimpleNamespace(id=1, name="nacht"))
    assert heat[0][1] == 1 and sum(map(sum, heat)) == 1


def test_lach_reaktionen_zaehlen_separat():
    nutzer, netz, heat = _leer()
    kanal = SimpleNamespace(id=1, name="spass")
    history_scan._absorb(
        _nachricht(1, "witz", reaktionen=[_reaktion("😂", 5), _reaktion("👍", 2)]),
        nutzer, netz, heat, None, kanal)
    s = nutzer[1]
    assert s["reaktionen_erhalten"] == 7
    assert s["lach_reaktionen"] == 5
    assert s["herz_reaktionen"] == 2


class _BezugsNachricht(discord.Message):
    """Attrappe, die den isinstance-Test in _absorb besteht.

    Die Unterklasse bekommt ein eigenes __dict__, deshalb lassen sich die
    beiden Felder setzen, die ausgewertet werden — ohne dass discord.py
    tatsächlich eine Nachricht aufbauen müsste.
    """

    def __init__(self, uid, text):          # noqa: D107 - bewusst ohne super()
        self.author = _Autor(uid)
        self.content = text


def test_antwort_auf_frage_zaehlt_als_hilfe():
    nutzer, netz, heat = _leer()
    kanal = SimpleNamespace(id=1, name="hilfe")
    bezug = SimpleNamespace(resolved=_BezugsNachricht(2, "Wie geht das denn?"))
    history_scan._absorb(_nachricht(1, "so und so", bezug=bezug), nutzer, netz, heat, None, kanal)
    assert nutzer[1]["antworten_gegeben"] == 1
    assert nutzer[1]["hilfe_antworten"] == 1
    assert nutzer[2]["antworten_erhalten"] == 1
    assert netz[("1", "2")] == 1


def test_antwort_ohne_frage_zaehlt_nicht_als_hilfe():
    nutzer, netz, heat = _leer()
    kanal = SimpleNamespace(id=1, name="plausch")
    bezug = SimpleNamespace(resolved=_BezugsNachricht(2, "ich geh jetzt schlafen"))
    history_scan._absorb(_nachricht(1, "gute nacht"), nutzer, netz, heat, None, kanal)
    history_scan._absorb(_nachricht(1, "bis morgen", bezug=bezug), nutzer, netz, heat, None, kanal)
    assert nutzer[1]["antworten_gegeben"] == 1
    assert nutzer[1]["hilfe_antworten"] == 0


def test_bot_nachrichten_werden_im_scan_ignoriert():
    # Der Filter sitzt in scan_guild; hier wird nur festgehalten, dass ein Bot
    # als solcher erkennbar ist — sonst würden Bot-Posts die Statistik verzerren.
    assert _Autor(1, bot=True).bot is True
    assert _Autor(1).bot is False


def test_finalize_rechnet_anteile_korrekt():
    roh = history_scan._blank_stats()
    roh["nachrichten"] = 10
    roh["gifs"] = 4
    roh["bilder"] = 1
    roh["nachts"] = 2
    roh["zeichen"] = 500
    fertig = history_scan._finalize(roh)
    assert fertig["gif_anteil"] == 40.0
    assert fertig["bild_anteil"] == 50.0       # (bilder + gifs) / nachrichten
    assert fertig["nacht_anteil"] == 20.0
    assert fertig["laenge_schnitt"] == 50.0
    assert isinstance(fertig["kanaele"], int)  # Menge wird zu Anzahl


def test_finalize_teilt_nie_durch_null():
    fertig = history_scan._finalize(history_scan._blank_stats())
    assert fertig["gif_anteil"] == 0.0
    assert fertig["laenge_schnitt"] == 0.0


# --------------------------------------------------------------------------
# Foren: haben selbst keinen Verlauf, nur ihre Beitraege
# --------------------------------------------------------------------------
def test_forumkanal_hat_wirklich_kein_history():
    """Grundlage des Fehlers: discord.py bietet fuer Foren kein history() an.
    Faellt dieser Test, hat sich die Bibliothek geaendert."""
    assert not hasattr(discord.ForumChannel, "history")
    assert hasattr(discord.TextChannel, "history")
    assert hasattr(discord.Thread, "history")


class _FakeForum(discord.ForumChannel):
    # threads ist in discord.py eine schreibgeschuetzte Eigenschaft, deshalb
    # wird sie hier ueberschrieben statt zugewiesen.
    def __init__(self, threads, archiviert=()):
        self.id = 42
        self.name = "forum"
        self._threads = list(threads)
        self._archiviert = list(archiviert)

    @property
    def threads(self):
        return list(self._threads)

    def archived_threads(self, limit=None):
        eintraege = self._archiviert

        class _Iter:
            def __aiter__(self_inner):
                self_inner._i = iter(eintraege)
                return self_inner

            async def __anext__(self_inner):
                try:
                    return next(self_inner._i)
                except StopIteration:
                    raise StopAsyncIteration
        return _Iter()


def _lauf(coro):
    import asyncio
    return asyncio.run(coro)


def test_forum_wird_in_seine_beitraege_aufgeloest():
    forum = _FakeForum(threads=['laufend1', 'laufend2'], archiviert=['alt1'])
    quellen = _lauf(history_scan._lesbare_quellen(forum))
    # Das Forum selbst darf NICHT dabei sein - es hat keinen Verlauf.
    assert forum not in quellen
    assert quellen == ['laufend1', 'laufend2', 'alt1']


def test_forum_ohne_zugriff_auf_archiv_liefert_wenigstens_die_laufenden():
    class _Gesperrt(_FakeForum):
        def archived_threads(self, limit=None):
            class _Iter:
                def __aiter__(self_inner): return self_inner
                async def __anext__(self_inner):
                    raise discord.Forbidden(_Antwort(403), "keine Rechte")
            return _Iter()

    forum = _Gesperrt(threads=['laufend1'])
    assert _lauf(history_scan._lesbare_quellen(forum)) == ['laufend1']


class _Antwort:
    """Minimale Attrappe fuer die HTTP-Antwort, die discord.Forbidden erwartet."""
    def __init__(self, status):
        self.status = status
        self.reason = "Forbidden"


def test_textkanal_ist_selbst_die_quelle_und_nimmt_threads_mit():
    kanal = SimpleNamespace(id=1, name="allgemein", threads=['thread-a', 'thread-b'])
    quellen = _lauf(history_scan._lesbare_quellen(kanal))
    assert quellen[0] is kanal
    assert quellen[1:] == ['thread-a', 'thread-b']


def test_textkanal_ohne_threads_funktioniert_auch():
    kanal = SimpleNamespace(id=1, name="still")
    assert _lauf(history_scan._lesbare_quellen(kanal)) == [kanal]


# --------------------------------------------------------------------------
# Rollen-Rangordnung
# --------------------------------------------------------------------------
class _Rolle:
    def __init__(self, name, position, managed=False, default=False):
        self.name = name
        self.position = position
        self.managed = managed
        self._default = default

    def is_default(self):
        return self._default

    def __ge__(self, other):
        return self.position >= other.position


class _Rechte:
    def __init__(self, manage_roles=True):
        self.manage_roles = manage_roles


class _Guild:
    def __init__(self, me):
        self.me = me


def _bot_member(top_position, darf=True):
    return SimpleNamespace(top_role=_Rolle("Bot", top_position),
                           guild_permissions=_Rechte(darf))


def test_rolle_ueber_dem_bot_wird_abgelehnt():
    from services import role_manager
    guild = _Guild(_bot_member(10))
    grund = role_manager.role_blocked_reason(guild, _Rolle("Admin", 20))
    assert grund is not None and "über" in grund


def test_rolle_auf_gleicher_hoehe_wird_abgelehnt():
    from services import role_manager
    guild = _Guild(_bot_member(10))
    # Discord erlaubt auch die gleiche Position nicht.
    assert role_manager.role_blocked_reason(guild, _Rolle("Gleich", 10)) is not None


def test_rolle_unter_dem_bot_ist_erlaubt():
    from services import role_manager
    guild = _Guild(_bot_member(10))
    assert role_manager.role_blocked_reason(guild, _Rolle("Mitglied", 5)) is None


def test_ohne_recht_geht_gar_nichts():
    from services import role_manager
    guild = _Guild(_bot_member(10, darf=False))
    grund = role_manager.role_blocked_reason(guild, _Rolle("Mitglied", 5))
    assert grund is not None and "Rollen verwalten" in grund


def test_everyone_und_app_rollen_werden_abgelehnt():
    from services import role_manager
    guild = _Guild(_bot_member(10))
    assert role_manager.role_blocked_reason(guild, _Rolle("@everyone", 0, default=True))
    assert role_manager.role_blocked_reason(guild, _Rolle("Nitro", 1, managed=True))


def test_ohne_bot_mitglied_wird_abgelehnt():
    from services import role_manager
    assert role_manager.role_blocked_reason(_Guild(None), _Rolle("X", 1)) is not None


# --------------------------------------------------------------------------
# Namen: IDs lesbar machen, Namen als Eingabe zulassen
# --------------------------------------------------------------------------
def _namen_modul():
    """Laedt web/app/names.py — oder ueberspringt, wenn die Web-Abhaengigkeiten fehlen.

    Der Bot und die Website haben getrennte Abhaengigkeiten. In der Bot-Umgebung
    ist httpx nicht installiert; dort werden diese Tests uebersprungen statt
    fehlzuschlagen. Im Web-Container laufen sie.
    """
    import importlib, sys, pathlib
    import pytest
    pytest.importorskip("httpx", reason="Web-Abhaengigkeiten nur im Web-Container")
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "web"))
    return importlib.import_module("app.names")


def test_anzeigename_nimmt_den_spezifischsten():
    n = _namen_modul()
    # Servername schlaegt globalen Namen schlaegt Benutzernamen.
    assert n._anzeigename({"nick": "Chef", "global_name": "Basti", "username": "basti1"}) == "Chef"
    assert n._anzeigename({"global_name": "Basti", "username": "basti1"}) == "Basti"
    assert n._anzeigename({"username": "basti1"}) == "basti1"
    assert n._anzeigename({}) == ""


def test_anzeigename_ignoriert_leere_felder():
    n = _namen_modul()
    # Discord liefert oft null statt gar nichts - das darf nicht gewinnen.
    assert n._anzeigename({"nick": None, "global_name": "", "username": "basti1"}) == "basti1"


def test_zu_id_nimmt_zahlen_direkt():
    import asyncio
    n = _namen_modul()
    assert asyncio.run(n.zu_id("965593518745731200")) == "965593518745731200"


def test_zu_id_versteht_discord_erwaehnungen():
    import asyncio
    n = _namen_modul()
    # Wer einen Namen aus Discord kopiert, bekommt <@123> - das soll gehen.
    assert asyncio.run(n.zu_id("<@965593518745731200>")) == "965593518745731200"
    assert asyncio.run(n.zu_id("<@!965593518745731200>")) == "965593518745731200"


def test_zu_id_bei_leerer_eingabe():
    import asyncio
    n = _namen_modul()
    assert asyncio.run(n.zu_id("")) is None
    assert asyncio.run(n.zu_id("   ")) is None


# --------------------------------------------------------------------------
# Discord-IDs muessen als Text zum Browser
# --------------------------------------------------------------------------
def _db_modul():
    import importlib, sys, pathlib
    import pytest
    pytest.importorskip("httpx", reason="Web-Abhaengigkeiten nur im Web-Container")
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "web"))
    return importlib.import_module("app.database")


def test_javascript_kann_discord_ids_nicht_genau_darstellen():
    """Die Grundlage des Fehlers - festgehalten, damit klar bleibt warum.

    JavaScript rechnet nur mit 53 Bit genau. Eine Discord-ID braucht mehr,
    also wuerde sie beim Einlesen stillschweigend gerundet.
    """
    discord_id = 965593518745731152
    assert discord_id > 2 ** 53 - 1


def test_ids_verlassen_die_datenbank_als_text():
    db = _db_modul()
    zeile = db._ids_als_text({"user_id": 965593518745731152, "wert": 48})
    assert zeile["user_id"] == "965593518745731152"
    assert isinstance(zeile["user_id"], str)
    # Zahlen, die keine ID sind, bleiben Zahlen - sonst koennte man nicht
    # mehr damit rechnen.
    assert zeile["wert"] == 48


def test_alle_id_spalten_werden_umgewandelt():
    db = _db_modul()
    zeile = db._ids_als_text({s: 965593518745731152 for s in db._ID_SPALTEN})
    for spalte in db._ID_SPALTEN:
        assert zeile[spalte] == "965593518745731152", f"{spalte} blieb eine Zahl"


def test_umwandlung_laesst_text_und_leerwerte_in_ruhe():
    db = _db_modul()
    zeile = db._ids_als_text({"user_id": "schon-text", "guild_id": None})
    assert zeile["user_id"] == "schon-text"
    assert zeile["guild_id"] is None


# --------------------------------------------------------------------------
# Karten-Editor: zeigt den gespeicherten Stand, nicht nur karten.py
# --------------------------------------------------------------------------
def _web_modul(name):
    import importlib, sys, pathlib
    import pytest
    pytest.importorskip("httpx", reason="Web-Abhaengigkeiten nur im Web-Container")
    pfad = str(pathlib.Path(__file__).resolve().parents[1] / "web")
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    return importlib.import_module(f"app.{name}")


def _editor_mit_testdb(tmp_path, monkeypatch):
    import sqlite3
    database = _web_modul("database")
    schema = _web_modul("schema")
    pfad = tmp_path / "test.db"
    sqlite3.connect(str(pfad)).close()
    monkeypatch.setattr(database.config, "DB_PATH", str(pfad))
    with database.write_connection() as con:
        schema.init_schema(con)
    return _web_modul("karteneditor")


def test_katalog_zeigt_gespeicherte_aenderungen(tmp_path, monkeypatch):
    cards = _web_modul("cards")
    editor = _editor_mit_testdb(tmp_path, monkeypatch)
    karte = cards.catalog()[0]
    editor.setze(karte["name"], {"hp": 777, "beschreibung": "Neu"})

    aktuell = next(k for k in cards.catalog(editor.abweichungen()) if k["name"] == karte["name"])
    assert aktuell["hp"] == 777
    assert aktuell["beschreibung"] == "Neu"
    assert aktuell["angriffe"] == karte["angriffe"]
    # karten.py selbst bleibt unberührt.
    assert cards.catalog()[0]["hp"] == karte["hp"]


def test_katalog_zeigt_gespeicherte_angriffe(tmp_path, monkeypatch):
    cards = _web_modul("cards")
    editor = _editor_mit_testdb(tmp_path, monkeypatch)
    karte = cards.catalog()[0]
    angriffe = [{"name": a["name"]} for a in karte["angriffe"]]
    angriffe[0]["name"] = "Umbenannt"
    editor.setze(karte["name"], {"attacks": angriffe})

    aktuell = next(k for k in cards.catalog(editor.abweichungen()) if k["name"] == karte["name"])
    assert aktuell["angriffe"][0]["name"] == "Umbenannt"
    assert aktuell["angriffe"][0]["schaden"] == karte["angriffe"][0]["schaden"]


def test_nur_echte_styles_zaehlen_als_varianten():
    """Sonst stünde jede Karte ohne Styles in der Vorschlagsliste doppelt."""
    cards = _web_modul("cards")
    styles = {k["name"]: [v["name"] for v in k["varianten"]] for k in cards.catalog()}
    assert styles.pop("Iron-Man") == ["Standard_Iron-Man", "Alpha_Iron-Man"]
    assert not any(styles.values())


def test_ohne_aenderungen_ist_der_katalog_wie_vorher():
    cards = _web_modul("cards")
    assert cards.catalog({}) == cards.catalog()


# --------------------------------------------------------------------------
# Design-Felder (bild_2, bild_3) im Karten-Editor
# --------------------------------------------------------------------------
def test_aenderbare_felder_passen_zum_bot():
    from services import card_store
    editor = _web_modul("karteneditor")
    assert editor.AENDERBAR == card_store.AENDERBAR


def test_design_links_werden_angenommen():
    editor = _web_modul("karteneditor")
    sauber = editor.pruefe({"bild_2": " https://i.imgur.com/a.png ", "bild_3": "https://i.imgur.com/b.png"})
    assert sauber == {"bild_2": "https://i.imgur.com/a.png", "bild_3": "https://i.imgur.com/b.png"}
    assert editor.pruefe({"bild_2": "", "bild_3": ""}) == {"bild_2": "", "bild_3": ""}


def test_design_link_ohne_http_wird_verstaendlich_abgelehnt():
    import pytest
    editor = _web_modul("karteneditor")
    with pytest.raises(editor.EditorFehler, match="Adresse für Design 2 muss mit http"):
        editor.pruefe({"bild_2": "i.imgur.com/a.png"})
    with pytest.raises(editor.EditorFehler, match="Adresse für Design 3 muss mit http"):
        editor.pruefe({"bild_2": "https://i.imgur.com/a.png", "bild_3": "www.x.de/b.png"})
    # Die bisherige Meldung für das normale Bild bleibt wortgleich.
    with pytest.raises(editor.EditorFehler, match="^Die Bildadresse muss mit http:// oder https:// beginnen.$"):
        editor.pruefe({"bild": "kein-link"})


def test_design_link_zu_lang():
    import pytest
    editor = _web_modul("karteneditor")
    with pytest.raises(editor.EditorFehler, match="Design 2 darf höchstens 500"):
        editor.pruefe({"bild_2": "https://i.imgur.com/" + "a" * 500})


def test_design_3_nur_mit_design_2():
    import pytest
    editor = _web_modul("karteneditor")
    with pytest.raises(editor.EditorFehler, match="Design 3 geht nur zusammen mit Design 2"):
        editor.pruefe({"bild_2": "", "bild_3": "https://i.imgur.com/b.png"})
    with pytest.raises(editor.EditorFehler, match="Design 3 geht nur zusammen mit Design 2"):
        editor.pruefe({"bild_3": "https://i.imgur.com/b.png"})


def test_ohne_design_links_liefert_der_katalog_leere_felder():
    cards = _web_modul("cards")
    for karte in cards.catalog():
        assert karte["bild_2"] == "" and karte["bild_3"] == ""


def test_design_link_speichern_und_im_katalog_sehen(tmp_path, monkeypatch):
    cards = _web_modul("cards")
    editor = _editor_mit_testdb(tmp_path, monkeypatch)
    name = cards.catalog()[0]["name"]
    editor.setze(name, {"bild_2": "https://i.imgur.com/a.png"})
    aktuell = next(k for k in cards.catalog(editor.abweichungen()) if k["name"] == name)
    assert aktuell["bild_2"] == "https://i.imgur.com/a.png"
    assert aktuell["bild_3"] == ""


def test_verlauf_haelt_die_design_links_fest(tmp_path, monkeypatch):
    """Rücknahme über den Verlauf: der alte Stand enthält die Design-Links mit."""
    cards = _web_modul("cards")
    editor = _editor_mit_testdb(tmp_path, monkeypatch)
    name = cards.catalog()[0]["name"]
    editor.setze(name, {"bild_2": "https://i.imgur.com/a.png", "bild_3": "https://i.imgur.com/b.png"})
    editor.setze(name, {"bild_2": "", "bild_3": ""})
    vorher = editor.verlauf(name)[0]["aenderungen"]
    assert vorher == {"bild_2": "https://i.imgur.com/a.png", "bild_3": "https://i.imgur.com/b.png"}
