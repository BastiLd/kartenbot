import json
import random
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from db import db_context
from karten import karten
from services.card_variants import base_card_name, build_runtime_card, has_exact_variant, normalize_owned_card_name
from services.card_pool import random_gameplay_card

# So viele Missionen darf ein Spieler pro Tag starten (Admins unbegrenzt).
MISSIONEN_PRO_TAG = 2
# Abstand zwischen zwei täglichen Belohnungen.
TAEGLICH_ABSTAND_SEKUNDEN = 24 * 60 * 60


def _berlin_midnight_epoch() -> int:
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp())


async def add_infinitydust(user_id: int, amount: int = 1) -> None:
    # Atomarer Upsert, damit parallele Gutschriften sich nicht gegenseitig überschreiben.
    async with db_context() as db:
        await db.execute(
            "INSERT INTO user_infinitydust (user_id, amount) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET amount = amount + excluded.amount",
            (user_id, int(amount)),
        )
        await db.commit()


async def get_infinitydust(user_id):
    async with db_context() as db:
        cursor = await db.execute("SELECT amount FROM user_infinitydust WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        return row[0] if row and row[0] else 0


async def add_units(user_id: int, amount: int = 1) -> None:
    if amount <= 0:
        return
    async with db_context() as db:
        await db.execute(
            "INSERT INTO user_units (user_id, amount) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET amount = amount + excluded.amount",
            (user_id, int(amount)),
        )
        await db.commit()


async def get_units(user_id: int) -> int:
    async with db_context() as db:
        cursor = await db.execute("SELECT amount FROM user_units WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        return int(row[0] or 0) if row else 0


async def spend_units(user_id: int, amount: int) -> bool:
    if amount <= 0:
        return True
    async with db_context() as db:
        # Atomar: nur abbuchen, wenn genug da ist. rowcount=0 -> nicht genug Guthaben.
        cursor = await db.execute(
            "UPDATE user_units SET amount = amount - ? WHERE user_id = ? AND amount >= ?",
            (int(amount), user_id, int(amount)),
        )
        if cursor.rowcount != 1:
            await db.commit()
            return False
        await db.commit()
        return True


async def spend_infinitydust(user_id, amount):
    async with db_context() as db:
        # Atomar: nur abbuchen, wenn genug da ist. rowcount=0 -> nicht genug Guthaben.
        cursor = await db.execute(
            "UPDATE user_infinitydust SET amount = amount - ? WHERE user_id = ? AND amount >= ?",
            (int(amount), user_id, int(amount)),
        )
        if cursor.rowcount != 1:
            await db.commit()
            return False
        await db.commit()
        return True


async def remove_infinitydust(user_id, amount):
    if amount <= 0:
        return 0
    async with db_context() as db:
        cursor = await db.execute("SELECT amount FROM user_infinitydust WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        current_dust = row[0] if row and row[0] else 0
        removed = min(int(current_dust), int(amount))
        new_amount = max(0, int(current_dust) - removed)
        if row:
            await db.execute("UPDATE user_infinitydust SET amount = ? WHERE user_id = ?", (new_amount, user_id))
        else:
            await db.execute("INSERT INTO user_infinitydust (user_id, amount) VALUES (?, 0)", (user_id,))
        await db.commit()
        return removed


async def log_admin_dust_action(
    actor_id: int,
    target_id: int,
    *,
    guild_id: int = 0,
    channel_id: int = 0,
    action: str,
    mode: str,
    requested_amount: int,
    applied_amount: int,
) -> None:
    async with db_context() as db:
        await db.execute(
            """
            INSERT INTO admin_dust_audit (
                actor_id,
                target_id,
                guild_id,
                channel_id,
                action,
                mode,
                requested_amount,
                applied_amount,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(actor_id or 0),
                int(target_id or 0),
                int(guild_id or 0),
                int(channel_id or 0),
                str(action or "give"),
                str(mode or "single"),
                int(requested_amount or 0),
                int(applied_amount or 0),
                int(time.time()),
            ),
        )
        await db.commit()


async def add_card_buff(user_id, card_name, buff_type, attack_number, buff_amount):
    normalized_card_name = base_card_name(card_name, cards=karten)
    async with db_context() as db:
        await db.execute(
            """
            INSERT INTO user_card_buffs
            (user_id, card_name, buff_type, attack_number, buff_amount)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, card_name, buff_type, attack_number)
            DO UPDATE SET
                buff_amount = user_card_buffs.buff_amount + excluded.buff_amount,
                created_at = CURRENT_TIMESTAMP
            """,
            (user_id, normalized_card_name, buff_type, attack_number, buff_amount),
        )
        await db.commit()


async def add_card_buff_capped(user_id, card_name, buff_type, attack_number, buff_amount, *, max_total: int) -> bool:
    """Wie :func:`add_card_buff`, aber nie über ``max_total`` hinaus. ``False`` = Grenze erreicht.

    Die Grenze prüft derselbe Schreibbefehl, der auch bucht. Sonst ließe sie sich mit
    mehreren gleichzeitig offenen /verbessern-Menüs überspringen.
    """
    normalized_card_name = base_card_name(card_name, cards=karten)
    async with db_context() as db:
        cursor = await db.execute(
            """
            INSERT INTO user_card_buffs (user_id, card_name, buff_type, attack_number, buff_amount)
            SELECT ?, ?, ?, ?, ? WHERE ? <= ?
            ON CONFLICT(user_id, card_name, buff_type, attack_number)
            DO UPDATE SET
                buff_amount = user_card_buffs.buff_amount + excluded.buff_amount,
                created_at = CURRENT_TIMESTAMP
            WHERE user_card_buffs.buff_amount + excluded.buff_amount <= ?
            """,
            (
                user_id, normalized_card_name, buff_type, int(attack_number), int(buff_amount),
                int(buff_amount), int(max_total),
                int(max_total),
            ),
        )
        await db.commit()
        return cursor.rowcount == 1


def _card_data_by_name(card_name: str) -> dict | None:
    return build_runtime_card(base_card_name(card_name, cards=karten), cards=karten)


def _attack_allows_damage_buff(attack: dict) -> bool:
    heal_data = attack.get("heal")
    if isinstance(heal_data, list) and len(heal_data) == 2:
        if int(heal_data[1] or 0) > 0:
            return False
    elif isinstance(heal_data, (int, float)) and int(heal_data) > 0:
        return False
    if float(attack.get("lifesteal_ratio", 0.0) or 0.0) > 0:
        return False
    if attack.get("effects"):
        return False
    self_damage = attack.get("self_damage", 0)
    if isinstance(self_damage, list) and len(self_damage) == 2:
        if max(int(self_damage[0] or 0), int(self_damage[1] or 0)) > 0:
            return False
    elif isinstance(self_damage, (int, float)):
        if int(self_damage) > 0:
            return False
    elif isinstance(self_damage, str):
        if int(self_damage or 0) > 0:
            return False
    else:
        return False
    max_damage = 0
    raw_damage = attack.get("damage", [0, 0])
    if isinstance(raw_damage, list) and len(raw_damage) == 2:
        max_damage = max(max_damage, int(raw_damage[1] or 0))
    elif isinstance(raw_damage, (int, float)):
        max_damage = max(max_damage, int(raw_damage))
    multi_hit = attack.get("multi_hit")
    if isinstance(multi_hit, dict):
        per_hit_damage = multi_hit.get("per_hit_damage")
        if isinstance(per_hit_damage, list) and len(per_hit_damage) == 2:
            max_damage = max(max_damage, int(per_hit_damage[1] or 0))
    return max_damage > 0


def _is_usable_damage_buff(card_name: str, attack_number: int) -> bool:
    """Passt die gekaufte Schadens-Verstärkung (noch) zu dieser Attacke?"""
    card_data = _card_data_by_name(card_name)
    attacks = list(card_data.get("attacks", [])) if isinstance(card_data, dict) else []
    attack_index = int(attack_number or 0) - 1
    return 0 <= attack_index < len(attacks) and _attack_allows_damage_buff(attacks[attack_index])


async def remove_invalid_damage_card_buffs(*, user_id: int | None = None, card_name: str | None = None) -> int:
    query = (
        "SELECT user_id, card_name, attack_number "
        "FROM user_card_buffs WHERE buff_type = 'damage'"
    )
    params: list[object] = []
    if user_id is not None:
        query += " AND user_id = ?"
        params.append(int(user_id))
    if card_name is not None:
        query += " AND card_name = ?"
        params.append(str(card_name))

    async with db_context() as db:
        cursor = await db.execute(query, tuple(params))
        rows = await cursor.fetchall()
        invalid_rows: list[tuple[int, str, int]] = []
        for row in rows:
            current_card_name = str(row["card_name"] or "")
            attack_number = int(row["attack_number"] or 0)
            if not _is_usable_damage_buff(current_card_name, attack_number):
                invalid_rows.append((int(row["user_id"] or 0), current_card_name, attack_number))
        if invalid_rows:
            await db.executemany(
                """
                DELETE FROM user_card_buffs
                WHERE user_id = ? AND card_name = ? AND buff_type = 'damage' AND attack_number = ?
                """,
                invalid_rows,
            )
            await db.commit()
        return len(invalid_rows)


async def get_card_buffs(user_id: int, card_name: str) -> list[tuple[str, int, int]]:
    normalized_card_name = base_card_name(card_name, cards=karten)
    async with db_context() as db:
        cursor = await db.execute(
            """
            SELECT buff_type, attack_number, buff_amount
            FROM user_card_buffs
            WHERE user_id = ? AND card_name = ?
            """,
            (user_id, normalized_card_name),
        )
        rows = await cursor.fetchall()
    # Unpassende Verstärkungen nur ausblenden, nicht löschen: Der Spieler hat dafür
    # bezahlt. Wird die Karte auf der Website zurückgeändert, gelten sie wieder.
    return [
        (str(row[0] or ""), int(row[1] or 0), int(row[2] or 0))
        for row in rows
        if str(row[0] or "") != "damage" or _is_usable_damage_buff(normalized_card_name, int(row[1] or 0))
    ]


async def add_karte(user_id, karten_name):
    normalized_name = normalize_owned_card_name(karten_name, cards=karten)
    async with db_context() as db:
        await db.execute(
            "INSERT INTO user_karten (user_id, karten_name, anzahl) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, karten_name) DO UPDATE SET anzahl = anzahl + 1",
            (user_id, normalized_name),
        )
        await db.commit()


async def check_and_add_karte(user_id, karte):
    if await add_exact_card_variant_once(user_id, karte["name"]):
        return True
    await add_infinitydust(user_id, 1)
    return False


async def add_karte_amount(user_id, karten_name, amount: int):
    if amount <= 0:
        return
    normalized_name = normalize_owned_card_name(karten_name, cards=karten)
    async with db_context() as db:
        await db.execute(
            "INSERT INTO user_karten (user_id, karten_name, anzahl) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, karten_name) DO UPDATE SET anzahl = anzahl + excluded.anzahl",
            (user_id, normalized_name, amount),
        )
        await db.commit()


async def remove_karte_amount(user_id, karten_name, amount: int) -> int:
    if amount <= 0:
        return 0
    normalized_name = normalize_owned_card_name(karten_name, cards=karten)
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT anzahl FROM user_karten WHERE user_id = ? AND karten_name = ?",
            (user_id, normalized_name),
        )
        row = await cursor.fetchone()
        if not row:
            return 0
        current = row[0] or 0
        new_amount = current - amount
        if new_amount <= 0:
            await db.execute(
                "DELETE FROM user_karten WHERE user_id = ? AND karten_name = ?",
                (user_id, normalized_name),
            )
            await db.commit()
            return 0
        await db.execute(
            "UPDATE user_karten SET anzahl = ? WHERE user_id = ? AND karten_name = ?",
            (new_amount, user_id, normalized_name),
        )
        await db.commit()
        return new_amount


async def add_mission_reward(user_id, *, alpha_enabled: bool = True):
    karte = random_gameplay_card(karten, alpha_enabled=alpha_enabled, context="mission_reward")
    is_new_card = await check_and_add_karte(user_id, karte)
    return karte, is_new_card


async def get_mission_count(user_id):
    """Wie viele Missionen heute schon gezählt wurden (ein Stand von gestern zählt als 0)."""
    today_start = _berlin_midnight_epoch()

    async with db_context() as db:
        cursor = await db.execute(
            "SELECT mission_count, last_mission_reset FROM user_daily WHERE user_id = ?",
            (user_id,),
        )
        row = await cursor.fetchone()

    if not row or row[1] is None or int(row[1]) < today_start:
        return 0
    return int(row[0] or 0)


# In user_daily teilen sich drei Funktionen eine Zeile pro Spieler: die tägliche
# Belohnung (last_daily), der Missionszähler und used_invite. Deshalb hier NIE
# "INSERT OR REPLACE" benutzen: Das ersetzt die ganze Zeile und löscht die Werte
# der anderen. Jede Funktion schreibt nur ihre eigenen Spalten.
_MISSION_ZAEHLEN_SQL = """
    INSERT INTO user_daily (user_id, mission_count, last_mission_reset) VALUES (?, 1, ?)
    ON CONFLICT(user_id) DO UPDATE SET
        mission_count = CASE
            WHEN COALESCE(user_daily.last_mission_reset, 0) < excluded.last_mission_reset THEN 1
            ELSE COALESCE(user_daily.mission_count, 0) + 1
        END,
        last_mission_reset = excluded.last_mission_reset
"""


async def claim_mission_slot(user_id: int, limit: int = MISSIONEN_PRO_TAG) -> bool:
    """Verbraucht eine der heutigen Missionen. False = das Tageslimit ist erreicht.

    Prüfen und Zählen passieren in einem einzigen Schreibbefehl. So kommt man auch
    mit mehreren gleichzeitig offenen Missionen nicht über das Limit.
    """
    if int(limit) <= 0:
        return False
    async with db_context() as db:
        cursor = await db.execute(
            _MISSION_ZAEHLEN_SQL
            + """
            WHERE COALESCE(user_daily.last_mission_reset, 0) < excluded.last_mission_reset
               OR COALESCE(user_daily.mission_count, 0) < ?
            """,
            (user_id, _berlin_midnight_epoch(), int(limit)),
        )
        await db.commit()
        return cursor.rowcount == 1


async def release_mission_slot(user_id: int) -> None:
    """Gibt eine gerade verbrauchte Mission zurück, weil sie gar nicht starten konnte."""
    async with db_context() as db:
        await db.execute(
            "UPDATE user_daily SET mission_count = MAX(COALESCE(mission_count, 0) - 1, 0) "
            "WHERE user_id = ? AND COALESCE(last_mission_reset, 0) >= ?",
            (user_id, _berlin_midnight_epoch()),
        )
        await db.commit()


async def claim_daily_reward(user_id: int, now: int, *, ignore_cooldown: bool = False) -> int:
    """Beansprucht die tägliche Belohnung. 0 = beansprucht, sonst die Restzeit in Sekunden.

    Ein einziger Schreibbefehl entscheidet, deshalb zahlt auch ein mehrfacher Klick
    im selben Moment nur einmal aus.
    """
    now = int(now)
    async with db_context() as db:
        cursor = await db.execute(
            """
            INSERT INTO user_daily (user_id, last_daily) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET last_daily = excluded.last_daily
            WHERE ? OR COALESCE(user_daily.last_daily, 0) <= excluded.last_daily - ?
            """,
            (user_id, now, 1 if ignore_cooldown else 0, TAEGLICH_ABSTAND_SEKUNDEN),
        )
        await db.commit()
        if cursor.rowcount == 1:
            return 0
        cursor = await db.execute("SELECT last_daily FROM user_daily WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
    letzte = int(row[0] or 0) if row else 0
    return max(1, letzte + TAEGLICH_ABSTAND_SEKUNDEN - now)


async def get_team(user_id: int) -> list[int]:
    async with db_context() as db:
        cursor = await db.execute("SELECT team FROM user_teams WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        if row and row[0]:
            return json.loads(row[0])
        return []


async def set_team(user_id: int, team: list[int]) -> None:
    async with db_context() as db:
        await db.execute("INSERT OR REPLACE INTO user_teams (user_id, team) VALUES (?, ?)", (user_id, json.dumps(team)))
        await db.commit()


async def get_user_karten(user_id: int) -> list[tuple[str, int]]:
    async with db_context() as db:
        cursor = await db.execute("SELECT karten_name, anzahl FROM user_karten WHERE user_id = ?", (user_id,))
        rows = await cursor.fetchall()
        return [(normalize_owned_card_name(row[0], cards=karten), int(row[1] or 0)) for row in rows]


async def get_last_karte(user_id):
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT karten_name FROM user_karten WHERE user_id = ? ORDER BY rowid DESC LIMIT 1",
            (user_id,),
        )
        row = await cursor.fetchone()
        return normalize_owned_card_name(row[0], cards=karten) if row else None


async def has_exact_card_variant(user_id: int, karten_name: str) -> bool:
    user_cards = await get_user_karten(user_id)
    return has_exact_variant(user_cards, karten_name, cards=karten)


async def add_exact_card_variant_once(user_id: int, karten_name: str) -> bool:
    """Gibt die Karte, wenn der Spieler sie noch nicht hat. ``False`` = hatte er schon."""
    normalized_name = normalize_owned_card_name(karten_name, cards=karten)
    async with db_context() as db:
        cursor = await db.execute(
            "INSERT INTO user_karten (user_id, karten_name, anzahl) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, karten_name) DO UPDATE SET anzahl = 1 WHERE COALESCE(user_karten.anzahl, 0) <= 0",
            (user_id, normalized_name),
        )
        await db.commit()
        return cursor.rowcount == 1


# Alles, was einer Person gehört. Die Website führt dieselbe Liste (web/app/actions.py,
# _USER_TABLES), tests/test_wirtschaft.py vergleicht beide.
#
# Bewusst NICHT dabei: invite_pending und invite_history. Sie verhindern, dass dieselbe
# Einladung nach dem Löschen ein zweites Mal belohnt wird.
USER_DATA_TABLES: tuple[tuple[str, str], ...] = (
    ("user_karten", "user_id"),
    ("user_teams", "user_id"),
    ("user_daily", "user_id"),
    ("user_infinitydust", "user_id"),
    ("user_units", "user_id"),
    ("user_card_buffs", "user_id"),
    ("user_seen_channels", "user_id"),
    ("user_designs", "user_id"),
    ("user_design_wahl", "user_id"),
    ("belohnungs_protokoll", "user_id"),
    ("level_rueckfragen", "user_id"),
    ("invite_stats", "user_id"),
    ("tradingpost", "seller_id"),
)


async def delete_user_data(user_id: int) -> None:
    async with db_context() as db:
        for table, column in USER_DATA_TABLES:
            await db.execute(f"DELETE FROM {table} WHERE {column} = ?", (user_id,))  # noqa: S608
        await db.commit()
