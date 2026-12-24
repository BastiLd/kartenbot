"""Alle Lese-Auswertungen (read-only Verbindung).

Zeitraum-Schlüssel: today / 7d / 30d / 90d / all — Tagesgrenzen in der
eingestellten Zeitzone, genau wie services/stats_export.py im Bot.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config
from .database import fetch_all, fetch_one, read_connection, scalar

TZ = ZoneInfo(config.TIMEZONE)
EVENT_CAP = 200_000

RANGES = {
    "today": "Heute", "7d": "7 Tage", "30d": "30 Tage",
    "90d": "90 Tage", "all": "Gesamt",
}


def range_to_since(range_key: str) -> int:
    """Startzeitpunkt als Unix-Zeit. 0 bedeutet: alles."""
    now = datetime.now(TZ)
    if range_key == "today":
        return int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    for key, days in (("7d", 7), ("30d", 30), ("90d", 90)):
        if range_key == key:
            return int((now - timedelta(days=days)).timestamp())
    return 0


def _payload(raw) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _liste(raw) -> list:
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _events(con, since: int, where: str = "", params: tuple = ()) -> list[dict]:
    clause = "WHERE created_at >= ?" if since else "WHERE 1=1"
    sql = (f"SELECT * FROM analytics_events {clause} {where} "
           f"ORDER BY created_at ASC LIMIT {EVENT_CAP}")
    return fetch_all(con, sql, (since, *params) if since else params)


def _day(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, TZ).strftime("%Y-%m-%d")


def _top(counter: Counter, limit: int = 15) -> list[dict]:
    return [{"name": name, "count": count} for name, count in counter.most_common(limit)]


# ------------------------------------------------------------------ Zustand --
def overview() -> dict:
    from .logparse import health_from_log

    health = health_from_log()
    db_file = Path(config.DB_PATH)
    with read_connection() as con:
        heartbeat = fetch_one(con, "SELECT value FROM bot_settings WHERE key = 'heartbeat_at'")
        started = fetch_one(con, "SELECT value FROM bot_settings WHERE key = 'started_at'")
        counts = {
            "spieler": scalar(con, "SELECT COUNT(DISTINCT user_id) FROM user_karten"),
            "karten_gesamt": scalar(con, "SELECT COALESCE(SUM(anzahl), 0) FROM user_karten"),
            "dust_gesamt": scalar(con, "SELECT COALESCE(SUM(amount), 0) FROM user_infinitydust"),
            "units_gesamt": scalar(con, "SELECT COALESCE(SUM(amount), 0) FROM user_units"),
            "teams": scalar(con, "SELECT COUNT(*) FROM user_teams"),
            "server": scalar(con, "SELECT COUNT(*) FROM guild_config"),
            "sitzungen": scalar(
                con, "SELECT COUNT(*) FROM active_sessions WHERE status = 'active'"),
        }
        letzte_aktionen = fetch_all(
            con, "SELECT created_at, event_type, command_name, actor_user_id, guild_id "
                 "FROM analytics_events ORDER BY created_at DESC LIMIT 20")

    now = datetime.now(TZ).timestamp()
    beat = int(heartbeat["value"]) if heartbeat and str(heartbeat["value"]).isdigit() else 0
    start = int(started["value"]) if started and str(started["value"]).isdigit() else 0
    online = bool(beat) and (now - beat) < 180

    return {
        "online": online,
        "letzter_lebenszeichen": beat or None,
        "gestartet_am": start or None,
        "laufzeit_sekunden": int(now - start) if start else None,
        "db_groesse": db_file.stat().st_size if db_file.exists() else 0,
        "log": health,
        "zahlen": counts,
        "letzte_aktionen": letzte_aktionen,
        "version": config.VERSION,
    }


# ------------------------------------------------------------------ Spieler --
def players(limit: int = 50, search: str = "") -> dict:
    with read_connection() as con:
        where, params = "", ()
        if search.strip():
            where = "WHERE user_id LIKE ?"
            params = (f"%{search.strip()}%",)
        top_karten = fetch_all(
            con, f"SELECT user_id, SUM(anzahl) AS wert FROM user_karten {where} "
                 f"GROUP BY user_id ORDER BY wert DESC LIMIT ?", params + (limit,))
        top_dust = fetch_all(
            con, f"SELECT user_id, amount AS wert FROM user_infinitydust {where} "
                 f"ORDER BY amount DESC LIMIT ?", params + (limit,))
        top_units = fetch_all(
            con, f"SELECT user_id, amount AS wert FROM user_units {where} "
                 f"ORDER BY amount DESC LIMIT ?", params + (limit,))
        verteilung = fetch_all(
            con, "SELECT anzahl AS besitz, COUNT(*) AS spieler FROM ("
                 " SELECT user_id, COUNT(*) AS anzahl FROM user_karten GROUP BY user_id"
                 ") GROUP BY anzahl ORDER BY anzahl")
    return {"top_karten": top_karten, "top_dust": top_dust, "top_units": top_units,
            "kartenverteilung": verteilung}


def player_detail(user_id: str | int) -> dict:
    # Der Bot legt user_id als Zahl ab. SQLite vergleicht Zahl und Text nicht
    # miteinander — mit einem String als Parameter fände man nie etwas.
    uid = int(user_id)
    with read_connection() as con:
        karten = fetch_all(
            con, "SELECT karten_name, anzahl FROM user_karten WHERE user_id = ? "
                 "ORDER BY anzahl DESC, karten_name", (uid,))
        dust = scalar(con, "SELECT amount FROM user_infinitydust WHERE user_id = ?", (uid,))
        units = scalar(con, "SELECT amount FROM user_units WHERE user_id = ?", (uid,))
        team = fetch_one(con, "SELECT * FROM user_teams WHERE user_id = ?", (uid,))
        buffs = fetch_all(con, "SELECT * FROM user_card_buffs WHERE user_id = ?", (uid,))
        daily = fetch_one(con, "SELECT * FROM user_daily WHERE user_id = ?", (uid,))
        einladungen = fetch_one(con, "SELECT * FROM invite_stats WHERE user_id = ?", (uid,))
        ereignisse = fetch_all(
            con, "SELECT created_at, event_type, command_name, guild_id, hero_name, attack_name, "
                 "session_kind, actor_user_id, payload_json "
                 "FROM analytics_events WHERE actor_user_id = ? OR target_user_id = ? "
                 "ORDER BY created_at DESC LIMIT 2000", (uid, uid))
        ereignisse_gesamt = fetch_one(
            con, "SELECT COUNT(*) AS anzahl, MIN(created_at) AS zuerst FROM analytics_events "
                 "WHERE actor_user_id = ? OR target_user_id = ?", (uid, uid)) or {}
        missionen = fetch_all(
            con, "SELECT id, status, created_at, mission_data FROM mission_requests "
                 "WHERE user_id = ? ORDER BY created_at DESC LIMIT 50", (uid,))
        handel = fetch_all(
            con, "SELECT code, card_name, preis, timestamp FROM tradingpost "
                 "WHERE seller_id = ? ORDER BY timestamp DESC LIMIT 50", (uid,))
        einladungsverlauf = fetch_all(
            con, "SELECT inviter_id, invitee_id, status, created_at FROM invite_history "
                 "WHERE inviter_id = ? OR invitee_id = ? ORDER BY created_at DESC LIMIT 50",
            (uid, uid))
        dust_protokoll = fetch_all(
            con, "SELECT * FROM admin_dust_audit WHERE target_id = ? "
                 "ORDER BY created_at DESC LIMIT 50", (uid,))
        # Die Tabellen dieser Website legen IDs als Text ab — daher hier str().
        profile = fetch_all(
            con, "SELECT guild_id, stats_json, tags_json, ai_summary, updated_at "
                 "FROM member_profiles WHERE user_id = ?", (str(uid),))
        moderation = fetch_all(
            con, "SELECT * FROM mod_events WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
            (str(uid),))
        rollen_verlauf = fetch_all(
            con, "SELECT * FROM role_grants WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (str(uid),))

    for row in profile:
        row["stats"] = _payload(row.pop("stats_json", None))
        try:
            row["tags"] = json.loads(row.pop("tags_json", None) or "[]")
        except ValueError:
            row["tags"] = []
    for row in missionen:
        data = _payload(row.pop("mission_data", None))
        row["name"] = data.get("name") or data.get("mission") or data.get("title") or ""

    return {
        **_spielverlauf(str(uid), ereignisse),
        "ereignisse_gesamt": int(ereignisse_gesamt.get("anzahl") or 0),
        "zuerst_gesehen": ereignisse_gesamt.get("zuerst"),
        "zuletzt_gesehen": ereignisse[0]["created_at"] if ereignisse else None,
        "missionen": missionen,
        "handel": handel,
        "einladungsverlauf": einladungsverlauf,
        "user_id": str(uid),
        "karten": karten,
        "karten_gesamt": sum(k["anzahl"] for k in karten),
        "karten_verschieden": len(karten),
        "infinitydust": dust,
        "units": units,
        "team": _liste((team or {}).get("team")),
        "buffs": buffs,
        "daily": daily,
        "einladungen": einladungen,
        "ereignisse": ereignisse[:150],
        "dust_protokoll": dust_protokoll,
        "profile": profile,
        "moderation": moderation,
        "rollen_verlauf": rollen_verlauf,
    }


def _spielverlauf(uid: str, ereignisse: list[dict]) -> dict:
    """Aus den Ereignissen einer Person: Kämpfe, Vorlieben, Aktivität."""
    pro_tag: Counter = Counter()
    befehle: Counter = Counter()
    helden: Counter = Counter()
    kaempfe = []
    for e in ereignisse:
        if e.get("created_at"):
            pro_tag[_day(e["created_at"])] += 1
        data = _payload(e.pop("payload_json", None))
        # Bei Ereignissen, die jemand anderes ausgelöst hat, ist diese Person
        # nur das Ziel - die Vorlieben des anderen gehören nicht hierher.
        selbst = e.get("actor_user_id") == uid
        if selbst and e.get("command_name"):
            befehle[e["command_name"]] += 1
        if selbst and e.get("event_type") == "attack_used" and e.get("hero_name"):
            helden[e["hero_name"]] += 1
        if e.get("event_type") != "fight_result":
            continue
        # Alte Einträge kennen nur den Auslöser, und das war der Gewinner.
        gewonnen = str(data["winner_id"]) == uid if data.get("winner_id") else selbst
        eigen, fremd = ("winner", "loser") if gewonnen else ("loser", "winner")
        kaempfe.append({
            "created_at": e["created_at"], "gewonnen": gewonnen,
            "held": data.get(f"{eigen}_hero") or "?",
            "gegner_held": data.get(f"{fremd}_hero") or "?",
            "gegner_id": str(data.get(f"{fremd}_id") or ""),
            "runden": data.get("rounds"),
            "art": KAMPFARTEN.get(e.get("session_kind"), e.get("session_kind") or ""),
        })
    siege = sum(1 for k in kaempfe if k["gewonnen"])
    return {
        "kaempfe": kaempfe[:100],
        "siege": siege,
        "niederlagen": len(kaempfe) - siege,
        "siegquote": round(siege * 100 / len(kaempfe)) if kaempfe else None,
        "top_befehle": _top(befehle, 10),
        "top_helden": _top(helden, 10),
        "pro_tag": [{"tag": tag, "anzahl": n} for tag, n in sorted(pro_tag.items())][-60:],
    }


# ---------------------------------------------------------------- Statistik --
KAMPFARTEN = {"fight_pvp": "gegen Mitspieler", "fight_bot": "gegen den Bot",
              "mission": "Missionen"}


def statistics(range_key: str = "30d") -> dict:
    since = range_to_since(range_key)
    with read_connection() as con:
        events = _events(con, since)
        karten_top = fetch_all(
            con, "SELECT karten_name, SUM(anzahl) AS anzahl FROM user_karten "
                 "GROUP BY karten_name ORDER BY anzahl DESC LIMIT 20")
        einladungen = fetch_all(
            con, "SELECT user_id, completed_invites AS anzahl FROM invite_stats "
                 "WHERE completed_invites > 0 ORDER BY completed_invites DESC LIMIT 15")
        # Was gerade laeuft - eine Zahl, die man sonst nirgends sieht.
        laufende = fetch_all(
            con, "SELECT kind, COUNT(*) AS anzahl FROM active_sessions "
                 "WHERE status = 'active' GROUP BY kind ORDER BY anzahl DESC")
        # Aus der Zug-Mitschrift: wie lange wird im Schnitt überlegt?
        zuege = fetch_one(
            con, "SELECT COUNT(*) AS zuege, AVG(bedenkzeit_ms) AS schnitt, "
                 "COUNT(DISTINCT session_id) AS kaempfe FROM battle_moves") or {}
        anfragen = {
            name: fetch_all(con, f"SELECT status, COUNT(*) AS anzahl FROM {tabelle} "
                                 "WHERE COALESCE(created_at, 0) >= ? GROUP BY status "
                                 "ORDER BY anzahl DESC", (since,))
            for name, tabelle in (("kaempfe", "fight_requests"),
                                  ("missionen", "mission_requests"),
                                  ("einladungen", "invite_history"))}
        teams = fetch_all(con, "SELECT team FROM user_teams")
        daily_24h = scalar(con, "SELECT COUNT(*) FROM user_daily WHERE last_daily >= ?",
                           (int(datetime.now(TZ).timestamp()) - 86400,))

    aktive: Counter = Counter()
    teamgroessen: Counter = Counter()
    for zeile in teams:
        teamgroessen[len(_liste(zeile["team"]))] += 1
    pro_tag: Counter = Counter()
    pro_stunde = [0] * 24
    befehle: Counter = Counter()
    typen: Counter = Counter()
    helden: Counter = Counter()
    angriffe: Counter = Counter()
    held_angriff: Counter = Counter()
    kampfarten: Counter = Counter()
    rueckmeldungen = {"fehler": 0, "kein_fehler": 0}
    siege: defaultdict = defaultdict(lambda: {"siege": 0, "kaempfe": 0})

    for event in events:
        ts = event.get("created_at") or 0
        pro_tag[_day(ts)] += 1
        pro_stunde[datetime.fromtimestamp(ts, TZ).hour] += 1
        typ = event.get("event_type") or "?"
        typen[typ] += 1
        if event.get("actor_user_id"):
            aktive[event["actor_user_id"]] += 1
        if event.get("command_name"):
            befehle[event["command_name"]] += 1
        if event.get("hero_name"):
            helden[event["hero_name"]] += 1
        if event.get("attack_name"):
            angriffe[event["attack_name"]] += 1
        # Derselbe Angriffsname kommt bei mehreren Helden vor - erst die
        # Kombination sagt, welcher Zug tatsaechlich gespielt wurde.
        if event.get("hero_name") and event.get("attack_name"):
            held_angriff[f"{event['hero_name']} — {event['attack_name']}"] += 1
        if typ == "attack_used" and event.get("session_kind"):
            kampfarten[event["session_kind"]] += 1
        elif typ == "fight_feedback_bug":
            rueckmeldungen["fehler"] += 1
        elif typ == "fight_feedback_no_bug":
            rueckmeldungen["kein_fehler"] += 1
        elif typ == "fight_result":
            data = _payload(event.get("payload_json"))
            gewinner, verlierer = data.get("winner_hero"), data.get("loser_hero")
            if gewinner:
                siege[gewinner]["siege"] += 1
                siege[gewinner]["kaempfe"] += 1
            if verlierer:
                siege[verlierer]["kaempfe"] += 1

    siegquote = sorted(
        ({"held": held, "siege": w["siege"], "kaempfe": w["kaempfe"],
          "quote": round(w["siege"] * 100 / w["kaempfe"]) if w["kaempfe"] else 0}
         for held, w in siege.items() if w["kaempfe"] >= 3),
        key=lambda r: (-r["quote"], -r["kaempfe"]),
    )[:15]

    return {
        "zeitraum": range_key,
        "ereignisse_gesamt": len(events),
        "kaempfe_gesamt": typen.get("fight_result", 0),
        "angriffe_gesamt": typen.get("attack_used", 0),
        "pro_tag": [{"tag": tag, "anzahl": n} for tag, n in sorted(pro_tag.items())],
        "pro_stunde": [{"stunde": f"{h:02d}:00", "anzahl": n} for h, n in enumerate(pro_stunde)],
        "top_befehle": _top(befehle),
        "ereignistypen": _top(typen, 20),
        "top_helden": _top(helden),
        "top_angriffe": _top(angriffe),
        "top_zuege": _top(held_angriff),
        "kampfarten": [{"name": KAMPFARTEN.get(k, k), "anzahl": n}
                       for k, n in kampfarten.most_common()],
        "rueckmeldungen": rueckmeldungen,
        "siegquote": siegquote,
        "top_karten": karten_top,
        "top_einlader": einladungen,
        "aktive_spieler": len(aktive),
        "aktivste": [{"user_id": uid, "wert": n} for uid, n in aktive.most_common(12)],
        "teamgroessen": [{"name": f"{n} {'Karte' if n == 1 else 'Karten'}", "anzahl": anzahl}
                         for n, anzahl in sorted(teamgroessen.items())],
        "daily_24h": daily_24h,
        "anfragen": anfragen,
        "laufende_sitzungen": [{"name": KAMPFARTEN.get(z.get("kind"), z.get("kind") or "?"),
                                "anzahl": z.get("anzahl")} for z in laufende],
        "mitschrift": {
            "zuege": int(zuege.get("zuege") or 0),
            "kaempfe": int(zuege.get("kaempfe") or 0),
            "bedenkzeit_schnitt_s": round((zuege.get("schnitt") or 0) / 1000, 1),
        },
    }


# -------------------------------------------------------------------- Server --
def guild_settings(guild_id: str | None = None) -> list[dict]:
    with read_connection() as con:
        where = "WHERE guild_id = ?" if guild_id else ""
        # Bot-Tabellen: guild_id als Zahl. Eigene Tabellen: als Text.
        bot_params = (int(guild_id),) if guild_id else ()
        web_params = (str(guild_id),) if guild_id else ()
        guilds = fetch_all(con, f"SELECT * FROM guild_config {where}", bot_params)
        kanaele = fetch_all(con, f"SELECT * FROM guild_allowed_channels {where}", bot_params)
        sichtbarkeit = fetch_all(con, f"SELECT * FROM guild_message_visibility {where}", bot_params)
        schalter = fetch_all(con, f"SELECT * FROM guild_feature_toggles {where}", web_params)

    nach_server = defaultdict(list)
    for row in kanaele:
        nach_server[str(row["guild_id"])].append(row["channel_id"])
    sicht = defaultdict(dict)
    for row in sichtbarkeit:
        sicht[str(row["guild_id"])][row["message_key"]] = row["visibility"]
    flags = defaultdict(dict)
    for row in schalter:
        flags[str(row["guild_id"])][row["feature_key"]] = bool(row["enabled"])

    # guild_config bekommt erst eine Zeile, wenn dort etwas umgestellt wird. Ein
    # Server mit freigegebenen Kanälen kann deshalb darin fehlen.
    grunddaten = {str(row["guild_id"]): row for row in guilds}
    for gid in (*nach_server, *sicht, *flags):
        grunddaten.setdefault(gid, {})

    out = []
    for gid, row in grunddaten.items():
        out.append({
            "guild_id": gid,
            "wartungsmodus": bool(row.get("maintenance_mode")),
            "beta": bool(row.get("beta_enabled")),
            "alpha": bool(row.get("alpha_enabled")),
            "erlaubte_kanaele": nach_server.get(gid, []),
            "sichtbarkeit": sicht.get(gid, {}),
            "schalter": flags.get(gid, {}),
        })
    return out


def bot_settings() -> dict:
    with read_connection() as con:
        rows = fetch_all(con, "SELECT key, value FROM bot_settings")
    return {row["key"]: row["value"] for row in rows}


# ------------------------------------------------------------------ Analyse --
def scan_runs(guild_id: str | None = None, limit: int = 25) -> list[dict]:
    sql = "SELECT * FROM scan_runs"
    params: tuple = ()
    if guild_id:
        sql += " WHERE guild_id = ?"
        params = (str(guild_id),)
    sql += " ORDER BY id DESC LIMIT ?"
    with read_connection() as con:
        rows = fetch_all(con, sql, params + (int(limit),))
    for row in rows:
        row["summary"] = _payload(row.pop("summary_json", None))
        try:
            row["channels"] = json.loads(row.pop("channels_json", None) or "[]")
        except ValueError:
            row["channels"] = []
    return rows


def member_profiles(guild_id: str, limit: int = 500, tag: str = "") -> list[dict]:
    with read_connection() as con:
        rows = fetch_all(
            con, "SELECT * FROM member_profiles WHERE guild_id = ? "
                 "ORDER BY updated_at DESC LIMIT ?", (str(guild_id), int(limit)))
    out = []
    for row in rows:
        row["stats"] = _payload(row.pop("stats_json", None))
        try:
            row["tags"] = json.loads(row.pop("tags_json", None) or "[]")
        except ValueError:
            row["tags"] = []
        if tag and tag not in row["tags"]:
            continue
        out.append(row)
    return out


def mod_events(guild_id: str, limit: int = 200) -> list[dict]:
    with read_connection() as con:
        return fetch_all(
            con, "SELECT * FROM mod_events WHERE guild_id = ? ORDER BY created_at DESC LIMIT ?",
            (str(guild_id), int(limit)))


def card_testruns(karten_name: str | None = None, limit: int = 10) -> list[dict]:
    """Testläufe, neueste zuerst.

    Ohne Kartennamen kommen die letzten Läufe über alle Karten — das ist die
    Grundlage für eine spätere Gesamtübersicht.
    """
    sql = "SELECT * FROM card_testruns"
    params: tuple = ()
    if karten_name:
        sql += " WHERE karten_name = ?"
        params = (str(karten_name),)
    sql += " ORDER BY id DESC LIMIT ?"
    with read_connection() as con:
        rows = fetch_all(con, sql, params + (int(limit),))
    for row in rows:
        row["ergebnis"] = _payload(row.pop("ergebnis_json", None))
    return rows


def mitschrift_zahlen() -> dict:
    """Wie viel die Zug-Mitschrift schon gesammelt hat.

    „Nichts wird still gesammelt": Die Einstellungsseite soll zeigen, was da
    ist — und zwar bevor daraus je gelernt wird.
    """
    with read_connection() as con:
        gesamt = fetch_one(
            con, "SELECT COUNT(*) AS zuege, COUNT(DISTINCT session_id) AS kaempfe, "
                 "SUM(CASE WHEN ausgang IS NOT NULL THEN 1 ELSE 0 END) AS verwertbar, "
                 "SUM(CASE WHEN ist_bot = 1 THEN 1 ELSE 0 END) AS vom_bot, "
                 "MIN(erstellt_am) AS seit FROM battle_moves") or {}
        nach_art = fetch_all(
            con, "SELECT kampf_art, COUNT(*) AS zuege FROM battle_moves "
                 "GROUP BY kampf_art ORDER BY zuege DESC")
    return {
        "zuege": int(gesamt.get("zuege") or 0),
        "kaempfe": int(gesamt.get("kaempfe") or 0),
        # Nur Zuege aus zu Ende gespielten Kaempfen taugen zum Lernen - bei den
        # anderen ist nicht bekannt, ob die Entscheidungen zum Sieg fuehrten.
        "verwertbar": int(gesamt.get("verwertbar") or 0),
        "vom_bot": int(gesamt.get("vom_bot") or 0),
        "seit": gesamt.get("seit"),
        "nach_art": nach_art,
    }


def role_history(guild_id: str, limit: int = 200) -> list[dict]:
    with read_connection() as con:
        return fetch_all(
            con, "SELECT * FROM role_grants WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
            (str(guild_id), int(limit)))
