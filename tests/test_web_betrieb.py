"""Tests für das, was Kartenbot Web vom alten Dashboard übernommen hat.

Live-Betrieb, Bot-Log, ausführliche Spielerkarte und Update-Hinweis lagen
früher auf einer zweiten Website (Port 7859). Dazu kommt ein Fehler, der beim
Zusammenlegen aufgefallen ist: Gespeicherte Kartenänderungen standen nach dem
Neuladen nicht mehr im Editor. Und einer, den das alte Dashboard hinterlässt:
Es kann die Datenbank für Bot und Website blockieren.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("httpx", reason="Web-Abhaengigkeiten nur im Web-Container")

ROOT = Path(__file__).resolve().parents[1]
SERVER = 1100000000000000001
ANNA = 965593518745731152
BEN = 965593518745731163
THREAD = 1200000000000000007


@pytest.fixture
def web(tmp_path, monkeypatch):
    """Die Module der Website, mit einer frischen Datenbank vom Bot."""
    import importlib
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    from services import db as services_db

    pfad = tmp_path / "kartenbot.db"
    monkeypatch.setattr(services_db, "DB_PATH", str(pfad))

    async def anlegen():
        await services_db.close_db()
        await services_db.init_db()
        await services_db.close_db()

    asyncio.run(anlegen())

    class Web:
        def __getattr__(self, name):
            return importlib.import_module(f"app.{name}")

        def sql(self, befehl, *werte):
            with closing(sqlite3.connect(pfad)) as con, con:
                return con.execute(befehl, werte).fetchall()

    w = Web()
    monkeypatch.setattr(w.config, "DB_PATH", str(pfad))
    monkeypatch.setattr(w.config, "LOG_PATH", str(tmp_path / "bot.log"))
    with closing(sqlite3.connect(pfad)) as con, con:
        w.schema.init_schema(con)
    return w


def _sitzung(web, status, alter=0, thread=None):
    web.sql("INSERT INTO active_sessions (kind, guild_id, thread_id, status, updated_at) "
            "VALUES ('fight_pvp', ?, ?, ?, ?)", SERVER, thread, status, int(time.time()) - alter)
    return web.sql("SELECT MAX(session_id) FROM active_sessions")[0][0]


def _thread(web, nummer=THREAD, status="active", alter=0):
    web.sql("INSERT INTO managed_threads (thread_id, guild_id, kind, status, updated_at) "
            "VALUES (?, ?, 'fight', ?, ?)", nummer, SERVER, status, int(time.time()) - alter)


# --------------------------------------------------------------------------
# Live-Betrieb
# --------------------------------------------------------------------------
def test_uebersicht_geht_auch_mit_leerer_datenbank(web):
    daten = web.betrieb.uebersicht()
    assert daten["zahlen"] == {"sitzungen_offen": 0, "threads_offen": 0,
                               "timer": 0, "handelsposten": 0}
    assert web.betrieb.personen(daten) == []


def test_ids_kommen_auch_hier_als_text(web):
    """seller_id kennt database._ID_SPALTEN nicht, gerundet würde sie trotzdem."""
    web.sql("INSERT INTO tradingpost (code, seller_id, card_name, preis, timestamp) "
            "VALUES ('TP1', ?, 'Hulk', 50, 1)", ANNA)
    daten = web.betrieb.uebersicht()
    assert daten["handelsposten"][0]["seller_id"] == str(ANNA)
    assert web.betrieb.personen(daten) == [str(ANNA)]


def test_sitzung_beenden_geht_genau_einmal(web):
    nummer = _sitzung(web, "active")
    assert web.betrieb.sitzung_beenden(str(nummer))["vorher"] == "active"
    assert web.sql("SELECT status FROM active_sessions") == [("completed",)]
    with pytest.raises(web.actions.ActionError, match="schon beendet"):
        web.betrieb.sitzung_beenden(str(nummer))


@pytest.mark.parametrize("eingabe", ["", "abc", "0", "-3", None])
def test_sitzung_beenden_lehnt_unsinn_ab(web, eingabe):
    with pytest.raises(web.actions.ActionError):
        web.betrieb.sitzung_beenden(eingabe)


def test_abhaken_laesst_den_thread_in_discord_stehen(web, monkeypatch):
    async def darf_nicht(_):
        raise AssertionError("Abhaken darf Discord nicht anfassen")

    monkeypatch.setattr(web.discordapi, "delete_channel", darf_nicht)
    _thread(web)
    _sitzung(web, "active", thread=THREAD)
    ergebnis = asyncio.run(web.betrieb.thread_schliessen(str(THREAD), in_discord=False))
    assert ergebnis["sitzungen_beendet"] == 1
    assert web.sql("SELECT status FROM managed_threads") == [("deleted",)]


def test_fremde_kanaele_lassen_sich_nicht_loeschen(web, monkeypatch):
    """Sonst ließe sich über diesen Weg jeder beliebige Kanal entfernen."""
    geloescht = []

    async def merke(nummer):
        geloescht.append(nummer)

    monkeypatch.setattr(web.discordapi, "delete_channel", merke)
    with pytest.raises(web.actions.ActionError, match="nicht angelegt"):
        asyncio.run(web.betrieb.thread_schliessen("1400000000000000001", in_discord=True))
    assert geloescht == []


@pytest.mark.parametrize("status, erwartet", [(404, "deleted"), (403, "active")])
def test_discord_entscheidet_ob_der_eintrag_zugeht(web, monkeypatch, status, erwartet):
    """Schon weg ist in Ordnung. Fehlt das Recht, bleibt der Eintrag offen."""
    async def antwort(_):
        raise web.discordapi.DiscordError("nein", status=status)

    monkeypatch.setattr(web.discordapi, "delete_channel", antwort)
    _thread(web)
    if status == 404:
        assert asyncio.run(
            web.betrieb.thread_schliessen(str(THREAD), in_discord=True))["schon_weg"]
    else:
        with pytest.raises(web.discordapi.DiscordError):
            asyncio.run(web.betrieb.thread_schliessen(str(THREAD), in_discord=True))
    assert web.sql("SELECT status FROM managed_threads") == [(erwartet,)]


def test_aufraeumen_nennt_vorher_die_richtige_zahl_und_schont_laufendes(web):
    laeuft = _sitzung(web, "active")
    _sitzung(web, "completed")
    _sitzung(web, "active", alter=2 * 86400)
    versprochen = web.betrieb.uebersicht()["aufraeumbar"]["sitzungen"]
    ergebnis = web.betrieb.aufraeumen("sitzungen", actor="Test")
    assert ergebnis["entfernt"] == versprochen == 2
    assert web.sql("SELECT session_id FROM active_sessions") == [(laeuft,)]


def test_aufgeraeumtes_laesst_sich_zurueckholen(web):
    _sitzung(web, "completed")
    vorher = web.sql("SELECT * FROM active_sessions")
    ablage = web.betrieb.aufraeumen("sitzungen")["papierkorb_id"]
    assert web.sql("SELECT * FROM active_sessions") == []
    web.sicherung.hole_zurueck(ablage)
    assert web.sql("SELECT * FROM active_sessions") == vorher


def test_aufraeumen_kennt_nur_seine_drei_bereiche(web):
    with pytest.raises(web.actions.ActionError):
        web.betrieb.aufraeumen("user_karten")


def test_handelsposten_landet_im_papierkorb(web):
    web.sql("INSERT INTO tradingpost (code, seller_id, card_name, preis, timestamp) "
            "VALUES ('TP1', ?, 'Hulk', 50, 1)", ANNA)
    ergebnis = web.betrieb.handelsposten_loeschen("TP1", actor="Test")
    assert ergebnis["karte"] == "Hulk"
    assert web.sql("SELECT COUNT(*) FROM tradingpost") == [(0,)]
    web.sicherung.hole_zurueck(ergebnis["papierkorb_id"])
    assert web.sql("SELECT code, seller_id FROM tradingpost") == [("TP1", ANNA)]
    with pytest.raises(web.actions.ActionError):
        web.betrieb.handelsposten_loeschen("gibt-es-nicht")


# --------------------------------------------------------------------------
# Bot-Log
# --------------------------------------------------------------------------
def _schreibe_log(web, zeilen, versatz=0):
    """zeilen: (Sekunden vor jetzt, Stufe, Text). versatz: falsche Zeitzone."""
    jetzt = time.time()
    text = "".join(
        datetime.fromtimestamp(jetzt - vor + versatz, web.logparse.TZ)
        .strftime("%Y-%m-%d %H:%M:%S,000") + f" {stufe} bot {inhalt}\n"
        for vor, stufe, inhalt in zeilen)
    pfad = Path(web.config.LOG_PATH)
    pfad.write_text(text, encoding="utf-8")
    os.utime(pfad, (jetzt, jetzt))


def test_ohne_logdatei_gibt_es_keinen_fehler(web):
    assert web.logparse.read_log()["verfuegbar"] is False


def test_log_neueste_zuerst_und_nach_stufe(web):
    _schreibe_log(web, [(30, "INFO", "eins"), (20, "ERROR", "zwei\nTraceback\n  Datei x"),
                        (0, "WARNING", "drei")])
    log = web.logparse.read_log()
    assert [z["stufe"] for z in log["zeilen"]] == ["WARNING", "ERROR", "INFO"]
    assert log["anzahl"] == {"INFO": 1, "ERROR": 1, "WARNING": 1}

    nur = web.logparse.read_log(level="error,critical")
    assert nur["treffer"] == 1
    assert "Traceback" in nur["zeilen"][0]["verlauf"], "der Fehlerverlauf gehört dazu"


def test_suche_findet_auch_im_fehlerverlauf(web):
    _schreibe_log(web, [(5, "ERROR", "kaputt\nValueError: Hulk"), (0, "INFO", "ruhig")])
    assert web.logparse.read_log(search="hulk")["treffer"] == 1


@pytest.mark.parametrize("versatz", [0, -2 * 3600, 5 * 3600])
def test_letzte_24_stunden_stimmen_auch_bei_anderer_zeitzone(web, versatz):
    """Läuft der Bot in UTC, wäre ein Fehler von vor 23 Stunden sonst weg."""
    _schreibe_log(web, [(25 * 3600, "ERROR", "alt"), (23 * 3600, "ERROR", "neu"),
                        (0, "INFO", "jetzt")], versatz)
    zustand = web.logparse.health_from_log()
    assert zustand["fehler_24h"] == 1
    assert "neu" in zustand["letzte_fehler"][0]["text"]


# --------------------------------------------------------------------------
# Spielerkarte und Statistik
# --------------------------------------------------------------------------
def _ereignis(web, typ, von, an=None, **daten):
    web.sql("INSERT INTO analytics_events (created_at, event_type, guild_id, session_kind, "
            "actor_user_id, target_user_id, command_name, hero_name, payload_json) "
            "VALUES (?, ?, ?, 'fight_pvp', ?, ?, ?, ?, ?)", int(time.time()) - 60, typ, SERVER,
            von, an, daten.pop("befehl", None), daten.pop("held", None), json.dumps(daten))


def test_spielerkarte_zaehlt_siege_fuer_beide_seiten(web):
    _ereignis(web, "fight_result", ANNA, BEN, winner_id=ANNA, loser_id=BEN,
              winner_hero="Hulk", loser_hero="Thor", rounds=7)
    anna, ben = (web.queries.player_detail(p) for p in (ANNA, BEN))
    assert (anna["siege"], anna["niederlagen"], anna["siegquote"]) == (1, 0, 100)
    assert (ben["siege"], ben["niederlagen"], ben["siegquote"]) == (0, 1, 0)
    assert ben["kaempfe"][0]["held"] == "Thor"
    assert ben["kaempfe"][0]["gegner_id"] == str(ANNA)


def test_vorlieben_anderer_zaehlen_nicht_mit(web):
    _ereignis(web, "command_used", BEN, ANNA, befehl="kampf")
    _ereignis(web, "attack_used", BEN, ANNA, held="Thor")
    anna = web.queries.player_detail(ANNA)
    assert anna["top_befehle"] == [] and anna["top_helden"] == []
    assert anna["ereignisse_gesamt"] == 2


def test_spielerkarte_ohne_einen_einzigen_kampf(web):
    detail = web.queries.player_detail(ANNA)
    assert detail["siegquote"] is None, "0 % würde heißen: alles verloren"
    assert detail["team"] == []


def test_statistik_zaehlt_nur_laufende_sitzungen(web):
    _sitzung(web, "active")
    _sitzung(web, "completed")
    web.sql("INSERT INTO invite_stats (user_id, completed_invites) VALUES (?, 3)", ANNA)
    daten = web.queries.statistics("30d")
    assert sum(z["anzahl"] for z in daten["laufende_sitzungen"]) == 1
    assert daten["top_einlader"] == [{"user_id": str(ANNA), "anzahl": 3}]


# --------------------------------------------------------------------------
# Kartenänderungen
# --------------------------------------------------------------------------
def test_gespeicherte_kartenaenderung_steht_im_katalog(web):
    """Vorher kam nach dem Speichern der alte Wert zurück ins Feld. Das nächste
    Speichern hätte die Änderung damit unbemerkt wieder aufgehoben."""
    original = web.cards.catalog()[0]
    neu = original["hp"] + 11
    web.karteneditor.setze(original["name"], {"hp": neu})

    katalog = {k["name"]: k for k in web.cards.catalog(web.karteneditor.abweichungen())}
    assert katalog[original["name"]]["hp"] == neu
    assert web.cards.catalog()[0]["hp"] == original["hp"], "die Datei selbst bleibt, wie sie ist"


def test_katalog_kommt_auch_ohne_datenbank(web, monkeypatch, tmp_path):
    monkeypatch.setattr(web.config, "DB_PATH", str(tmp_path / "fehlt.db"))
    assert web.karteneditor.abweichungen() == {}


# --------------------------------------------------------------------------
# Einstellungen und Update-Hinweis
# --------------------------------------------------------------------------
def test_entfallene_einstellung_blockiert_das_speichern_nicht(web):
    """Ein Browser mit alter Oberfläche schickt dashboard.url noch mit."""
    web.settings.set_many({"dashboard.url": "http://x/", "mitschrift.aktiv": "1"})
    assert web.settings.get("mitschrift.aktiv") == "1"
    assert "dashboard.url" not in {e["key"] for e in web.settings.describe()}
    with pytest.raises(ValueError):
        web.settings.set_many({"gibt.es.nicht": "1"})


@pytest.mark.parametrize("antwort, neu", [
    ("99.0.0\n", True), ("0.0.1", False), ("<html>Fehlerseite</html>", False), (None, False)])
def test_update_hinweis_nur_bei_wirklich_neuerer_version(web, monkeypatch, antwort, neu):
    httpx = web.aktualisierung.httpx
    echt = httpx.AsyncClient

    def liefere(request):
        if antwort is None:
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(200, text=antwort)

    monkeypatch.setattr(web.aktualisierung, "_stand", {"am": 0.0, "neueste": ""})
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: echt(transport=httpx.MockTransport(liefere), **kw))
    assert asyncio.run(web.aktualisierung.pruefe())["neu"] is neu


def test_versionen_werden_als_zahlen_verglichen(web):
    assert web.aktualisierung._teile("1.10.0") > web.aktualisierung._teile("1.9.9")


# --------------------------------------------------------------------------
# Blockierte Datenbank
# --------------------------------------------------------------------------
def _backend(web, monkeypatch):
    """Das Backend, als wäre es gerade erst gestartet."""
    from fastapi.testclient import TestClient
    # conftest.py ersetzt get_running_loop für die Discord-Tests. Der TestClient
    # hielte sich damit für schon gestartet.
    monkeypatch.setattr(asyncio, "get_running_loop", asyncio.events.get_running_loop)
    monkeypatch.setattr(web.main, "_tabellen_fertig", False)
    monkeypatch.setattr(web.config, "WEB_PASSWORD", "geheim")
    return TestClient(web.main.app, base_url="http://192.168.68.10:8012",
                      client=("192.168.68.20", 50000))


def _ordner_statt_nebendateien(web):
    ordner = [Path(f"{web.config.DB_PATH}{endung}") for endung in ("-wal", "-shm")]
    for o in ordner:
        o.mkdir()
    return ordner


def test_ordner_von_docker_sperren_niemanden_mehr_aus(web, monkeypatch):
    """Startet das alte Dashboard, während der Bot steht, legt Docker -wal und
    -shm als Ordner an. Danach ging die Datenbank bei niemandem mehr auf."""
    from services import db as services_db

    async def bot_startet():
        try:
            await services_db.init_db()
        finally:
            await services_db.close_db()

    ordner = _ordner_statt_nebendateien(web)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(bot_startet())

    with _backend(web, monkeypatch) as seite:
        assert seite.get("/api/health").json()["datenbank"] is True
        assert seite.post("/api/auth/password", json={"password": "geheim"}).status_code == 200
    assert not any(o.is_dir() for o in ordner)
    asyncio.run(bot_startet())


def test_backend_laeuft_ohne_datenbank_weiter_und_sagt_warum(web, monkeypatch):
    """Früher brach es beim Start ab, und die Anmeldeseite zeigte nur 502."""
    web.sql("DROP TABLE web_auth")
    ordner = _ordner_statt_nebendateien(web)[0]
    inhalt = ordner / "inhalt.txt"
    inhalt.write_text("bleibt", encoding="utf-8")

    with _backend(web, monkeypatch) as seite:
        assert seite.get("/api/health").json() == {
            "ok": True, "version": web.config.VERSION, "datenbank": False}
        for antwort in (seite.get("/api/auth/status"),
                        seite.post("/api/auth/password", json={"password": "geheim"})):
            assert antwort.status_code == 503
            assert ordner.name in antwort.json()["error"]
        assert inhalt.exists()          # gelöscht werden nur leere Ordner

        # Hindernis weg: Der nächste Aufruf der Seite holt die Tabellen nach.
        inhalt.unlink()
        assert seite.get("/api/auth/status").status_code == 200
    assert web.sql("SELECT COUNT(*) FROM web_auth") == [(1,)]


def test_unlesbare_datenbank_steht_mit_grund_im_protokoll(web, monkeypatch, caplog):
    Path(web.config.DB_PATH).write_bytes(b"kein SQLite " * 100)
    with _backend(web, monkeypatch) as seite:
        assert seite.get("/api/health").json()["datenbank"] is False
        assert "lässt sich nicht öffnen" in seite.get("/api/auth/status").json()["error"]
    assert "kartenbot.db-wal" in caplog.text        # wie es im Ordner aussieht


# --------------------------------------------------------------------------
# Anmelden mit Discord
# --------------------------------------------------------------------------
def _mit_discord_anmelden(web, monkeypatch, discord, rueckgabe=None):
    """Passwort, dann zu Discord und zurück. discord(request) spielt Discord."""
    httpx = web.discordapi.httpx
    echt = httpx.AsyncClient
    monkeypatch.setattr(web.config, "DISCORD_CLIENT_ID", "111")
    monkeypatch.setattr(web.config, "DISCORD_CLIENT_SECRET", "geheim")
    monkeypatch.setattr(web.config, "OWNER_DISCORD_ID", str(ANNA))
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: echt(transport=httpx.MockTransport(discord), **kw))
    with _backend(web, monkeypatch) as seite:
        seite.post("/api/auth/password", json={"password": "geheim"})
        hin = httpx.URL(seite.get("/api/auth/discord/start").json()["url"]).params
        zurueck = seite.get("/api/auth/discord/callback", follow_redirects=False,
                            params={"state": hin["state"], "code": "abc"} | (rueckgabe or {}))
        return hin, zurueck, seite.get("/api/auth/status").json()["authenticated"]


def _discord(web, konto=ANNA, status=200, token=None):
    httpx = web.discordapi.httpx

    def antwort(request):
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(status, json=token or {"access_token": "t"})
        return httpx.Response(200, json={"id": str(konto), "username": "anna"})
    return antwort


def test_besitzer_kommt_mit_discord_hinein(web, monkeypatch):
    """Discord will die Rückkehr-Adresse beide Male genau gleich genannt bekommen."""
    anfragen = []
    antwort = _discord(web)

    def discord(request):
        anfragen.append(request.content.decode())
        return antwort(request)

    hin, zurueck, angemeldet = _mit_discord_anmelden(web, monkeypatch, discord)
    assert hin["redirect_uri"] == "http://192.168.68.10:8012/api/auth/discord/callback"
    assert web.main.urlencode({"redirect_uri": hin["redirect_uri"]}) in anfragen[0]
    assert (zurueck.status_code, zurueck.headers["location"], angemeldet) == (303, "/", True)


def test_rueckkehr_adresse_stimmt_auch_hinter_https(web):
    """Der Proxy spricht mit dem Backend http, der Browser mit dem Proxy https."""
    from starlette.requests import Request
    app = web.main.app
    anfrage = Request({"type": "http", "scheme": "http", "path": "/", "query_string": b"",
                       "server": ("10.0.0.1", 8090), "app": app, "router": app.router,
                       "headers": [(b"host", b"karten.example"),
                                   (b"x-forwarded-proto", b"https")]})
    assert (web.main._rueckkehr_adresse(anfrage)
            == "https://karten.example/api/auth/discord/callback")


@pytest.mark.parametrize("fall, rueckgabe, meldung", [
    ({}, {"error": "access_denied", "code": ""}, "bei Discord abgebrochen"),
    ({}, {"state": "fremd"}, "Der Login ist abgelaufen"),
    ({"konto": BEN}, None, "nicht der eingetragene Besitzer"),
    ({"status": 401, "token": {"error": "invalid_client"}}, None, "DISCORD_CLIENT_SECRET"),
    ({"status": 400, "token": {"error": "invalid_grant"}}, None, "Bitte noch einmal versuchen")])
def test_misslungener_discord_login_zeigt_eine_seite(web, monkeypatch, fall, rueckgabe, meldung):
    """Nach der Rückkehr von Discord stand dort bisher nur roher JSON-Text."""
    _, zurueck, angemeldet = _mit_discord_anmelden(
        web, monkeypatch, _discord(web, **fall), rueckgabe)
    assert zurueck.status_code >= 400 and not angemeldet
    assert zurueck.headers["content-type"].startswith("text/html")
    assert meldung in zurueck.text and 'href="/"' in zurueck.text


def test_discord_nicht_erreichbar_und_fremder_text_wird_entschaerft(web, monkeypatch):
    def discord(request):
        raise web.discordapi.httpx.ConnectError("offline", request=request)

    _, zurueck, _ = _mit_discord_anmelden(web, monkeypatch, discord)
    assert "Discord ist nicht erreichbar" in zurueck.text
    _, zurueck, _ = _mit_discord_anmelden(web, monkeypatch, discord,
                                          {"error": "<script>alert(1)</script>"})
    assert "<script>" not in zurueck.text and "&lt;script&gt;" in zurueck.text


# --------------------------------------------------------------------------
# Auslieferung
# --------------------------------------------------------------------------
def test_browser_laedt_nach_einem_update_die_neuen_dateien():
    """Ohne passende Nummer an der Adresse zeigt der Browser alte Dateien."""
    version = (ROOT / "web" / "VERSION").read_text(encoding="utf-8").strip()
    seite = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert re.findall(r"(style\.css|app\.js)\?v=([\d.]+)", seite) == [
        ("style.css", version), ("app.js", version)]
