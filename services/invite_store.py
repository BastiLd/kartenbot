from __future__ import annotations

import time
from typing import Any

from db import db_context
from invite_reward_config import INVITE_FIRST_REWARD_CARD_VARIANT, INVITE_FIRST_REWARD_FALLBACK_VARIANT
from karten import karten
from services import level_rewards
from services.card_variants import build_runtime_card
from services.user_data import add_infinitydust

INVITE_MAX_MEMBER_AGE_DAYS_KEY = "invite.max_member_age_days"
DEFAULT_INVITE_MAX_MEMBER_AGE_DAYS = 7


def invite_pair_key(guild_id: int, user_a: int, user_b: int) -> str:
    low, high = sorted((int(user_a), int(user_b)))
    return f"{int(guild_id)}:{low}:{high}"


def configured_first_invite_reward_card() -> dict[str, Any]:
    for candidate in (INVITE_FIRST_REWARD_CARD_VARIANT, INVITE_FIRST_REWARD_FALLBACK_VARIANT):
        card = build_runtime_card(candidate, cards=karten)
        if card is not None:
            return card
    raise ValueError(
        "No valid invite reward card configured. "
        "Check INVITE_FIRST_REWARD_CARD_VARIANT in invite_reward_config.py."
    )


async def get_invite_max_member_age_days() -> int:
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT value FROM bot_settings WHERE key = ?",
            (INVITE_MAX_MEMBER_AGE_DAYS_KEY,),
        )
        row = await cursor.fetchone()
        if row is None:
            return DEFAULT_INVITE_MAX_MEMBER_AGE_DAYS
        try:
            return max(0, int(row[0]))
        except (TypeError, ValueError):
            return DEFAULT_INVITE_MAX_MEMBER_AGE_DAYS


async def set_invite_max_member_age_days(days: int) -> int:
    normalized = max(0, int(days))
    async with db_context() as db:
        await db.execute(
            """
            INSERT INTO bot_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (INVITE_MAX_MEMBER_AGE_DAYS_KEY, str(normalized)),
        )
        await db.commit()
    return normalized


async def get_invite_completed_count(inviter_id: int) -> int:
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT completed_invites FROM invite_stats WHERE user_id = ?",
            (int(inviter_id),),
        )
        row = await cursor.fetchone()
        return int(row[0] or 0) if row else 0


async def find_existing_invite_pair(guild_id: int, user_a: int, user_b: int) -> dict[str, Any] | None:
    pair_key = invite_pair_key(guild_id, user_a, user_b)
    async with db_context() as db:
        cursor = await db.execute(
            """
            SELECT * FROM invite_pending
            WHERE guild_id = ?
            AND pair_key = ?
            AND status IN ('pending', 'completed')
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (int(guild_id), pair_key),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


# Ab so vielen abgeschlossenen Einladungen muss ein Admin jede weitere freigeben.
ADMIN_APPROVAL_FROM = 5


async def was_already_invited(guild_id: int, invitee_id: int) -> bool:
    """Hat diese Person auf dem Server schon einmal als Eingeladener gezählt?

    Ohne diese Prüfung ließ sich dieselbe Person von beliebig vielen Mitgliedern
    nacheinander „einladen“, und jedes Mal gab es Belohnungen.
    """
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT 1 FROM invite_pending WHERE guild_id = ? AND invitee_id = ? AND status = 'completed' LIMIT 1",
            (int(guild_id), int(invitee_id)),
        )
        return await cursor.fetchone() is not None


async def cancel_invite_pending(pending_id: int, status: str = "cancelled") -> bool:
    """Beendet eine offene Einladung ohne Belohnung. Das Paar ist danach wieder frei."""
    async with db_context() as db:
        cursor = await db.execute(
            "UPDATE invite_pending SET status = ? WHERE id = ? AND status = 'pending'",
            (str(status), int(pending_id)),
        )
        await db.execute(
            "UPDATE invite_history SET status = ? WHERE pending_id = ? AND status = 'pending'",
            (str(status), int(pending_id)),
        )
        await db.commit()
        return cursor.rowcount == 1


async def create_invite_pending(
    *,
    guild_id: int,
    channel_id: int,
    created_by_id: int,
    mode: str,
    inviter_id: int,
    invitee_id: int,
    invitee_is_admin: bool,
    need_admin: bool,
) -> tuple[int, bool]:
    now = int(time.time())
    pair_key = invite_pair_key(guild_id, inviter_id, invitee_id)
    normalized_mode = str(mode or "").strip() or "unknown"
    async with db_context() as db:
        cursor = await db.execute(
            """
            SELECT id FROM invite_pending
            WHERE guild_id = ?
            AND pair_key = ?
            AND status IN ('pending', 'completed')
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (int(guild_id), pair_key),
        )
        row = await cursor.fetchone()
        if row:
            return int(row["id"]), False

        cursor = await db.execute(
            """
            INSERT INTO invite_pending (
                guild_id, channel_id, message_id,
                created_by_id, mode,
                inviter_id, invitee_id, pair_key, invitee_is_admin,
                need_admin, inviter_ok, invitee_ok, admin_ok,
                created_at, status
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, 'pending')
            """,
            (
                int(guild_id),
                int(channel_id),
                int(created_by_id),
                normalized_mode,
                int(inviter_id),
                int(invitee_id),
                pair_key,
                1 if invitee_is_admin else 0,
                1 if need_admin else 0,
                now,
            ),
        )
        pending_id = int(cursor.lastrowid)
        await db.execute(
            """
            INSERT INTO invite_history (
                pending_id, guild_id, channel_id, message_id,
                created_by_id, mode, inviter_id, invitee_id, pair_key,
                created_at, status
            ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            (
                pending_id,
                int(guild_id),
                int(channel_id),
                int(created_by_id),
                normalized_mode,
                int(inviter_id),
                int(invitee_id),
                pair_key,
                now,
            ),
        )
        await db.commit()
        return pending_id, True


async def list_open_invites() -> list[dict[str, Any]]:
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT id, guild_id, channel_id, message_id, need_admin FROM invite_pending WHERE status = 'pending'"
        )
        return [dict(row) for row in await cursor.fetchall()]


async def set_invite_pending_message_id(pending_id: int, message_id: int) -> None:
    async with db_context() as db:
        await db.execute(
            "UPDATE invite_pending SET message_id = ? WHERE id = ? AND status = 'pending'",
            (int(message_id), int(pending_id)),
        )
        await db.execute(
            "UPDATE invite_history SET message_id = ? WHERE pending_id = ? AND status = 'pending'",
            (int(message_id), int(pending_id)),
        )
        await db.commit()


async def load_invite_pending(pending_id: int) -> dict[str, Any] | None:
    async with db_context() as db:
        cursor = await db.execute("SELECT * FROM invite_pending WHERE id = ?", (int(pending_id),))
        row = await cursor.fetchone()
        if row is None:
            return None
        return dict(row)


async def mark_invite_pending_flag(
    pending_id: int,
    *,
    inviter: bool = False,
    invitee: bool = False,
    admin: bool = False,
) -> dict[str, Any] | None:
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT * FROM invite_pending WHERE id = ? AND status = 'pending'",
            (int(pending_id),),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        # Nur das eigene Häkchen setzen: Klicken zwei Leute gleichzeitig, ginge sonst eines
        # verloren.
        await db.execute(
            """
            UPDATE invite_pending
            SET inviter_ok = MAX(inviter_ok, ?), invitee_ok = MAX(invitee_ok, ?), admin_ok = MAX(admin_ok, ?)
            WHERE id = ? AND status = 'pending'
            """,
            (1 if inviter else 0, 1 if invitee else 0, 1 if admin else 0, int(pending_id)),
        )
        await db.commit()
        cursor = await db.execute("SELECT * FROM invite_pending WHERE id = ?", (int(pending_id),))
        row = await cursor.fetchone()
        return dict(row) if row else None


async def finalize_invite_pending_if_ready(pending_id: int, *, alpha_enabled: bool) -> dict[str, Any] | None:
    """Schließt eine Einladung ab, sobald alle zugestimmt haben.

    ``None``: Es fehlt noch eine Zustimmung. ``{"blocked": ...}``: Sie darf (noch) nicht
    zählen, ``"needs_admin"`` oder ``"already_invited"``. Sonst die Belohnungen.
    """
    _ = alpha_enabled
    async with db_context() as db:
        cursor = await db.execute(
            "SELECT * FROM invite_pending WHERE id = ? AND status = 'pending'",
            (int(pending_id),),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        if not int(row["inviter_ok"] or 0) or not int(row["invitee_ok"] or 0):
            return None
        admin_ok = bool(int(row["admin_ok"] or 0))
        if int(row["need_admin"] or 0) and not admin_ok:
            return None

        inviter_id = int(row["inviter_id"])
        invitee_id = int(row["invitee_id"])
        invitee_is_admin = bool(int(row["invitee_is_admin"] or 0))

        # Beides noch einmal prüfen: Beim Anlegen können viele Einladungen gleichzeitig
        # offen sein, entscheidend ist der Stand beim Abschluss.
        cursor = await db.execute(
            "SELECT 1 FROM invite_pending WHERE guild_id = ? AND invitee_id = ? AND status = 'completed' LIMIT 1",
            (int(row["guild_id"]), invitee_id),
        )
        if await cursor.fetchone() is not None:
            for table, column in (("invite_pending", "id"), ("invite_history", "pending_id")):
                await db.execute(
                    f"UPDATE {table} SET status = 'cancelled' WHERE {column} = ? AND status = 'pending'",  # noqa: S608
                    (int(pending_id),),
                )
            await db.commit()
            return {"blocked": "already_invited"}
        cursor = await db.execute("SELECT completed_invites FROM invite_stats WHERE user_id = ?", (inviter_id,))
        stat_row = await cursor.fetchone()
        prior = int(stat_row[0] or 0) if stat_row else 0
        if prior >= ADMIN_APPROVAL_FROM and not admin_ok:
            await db.execute("UPDATE invite_pending SET need_admin = 1 WHERE id = ?", (int(pending_id),))
            await db.commit()
            return {"blocked": "needs_admin"}

        completed_at = int(time.time())
        await db.execute(
            "UPDATE invite_pending SET status = 'completed', completed_at = ? WHERE id = ?",
            (completed_at, int(pending_id)),
        )
        await db.execute(
            "UPDATE invite_history SET status = 'completed', completed_at = ? WHERE pending_id = ? AND status = 'pending'",
            (completed_at, int(pending_id)),
        )
        await db.execute(
            """
            INSERT INTO invite_stats (user_id, completed_invites) VALUES (?, 1)
            ON CONFLICT(user_id) DO UPDATE SET completed_invites = completed_invites + 1
            """,
            (inviter_id,),
        )
        if not invitee_is_admin:
            await db.execute(
                """
                INSERT INTO user_daily (user_id, used_invite) VALUES (?, 1)
                ON CONFLICT(user_id) DO UPDATE SET used_invite = 1
                """,
                (invitee_id,),
            )
        await db.commit()

    # Belohnungen nach level_reward_config (seit v2.5.0): Der Einlader bekommt
    # je nach Anzahl ein Design oder Staub, der Eingeladene immer Staub.
    # Die Karte Iron-Man gibt es hier nicht mehr.
    neue_anzahl = prior + 1
    ergebnis = await level_rewards.vergebe(
        inviter_id, level_rewards.einladung_belohnungen(neue_anzahl), level_rewards.QUELLE_EINLADUNG)
    eingeladener_staub = level_rewards.eingeladener_staub()
    await add_infinitydust(invitee_id, eingeladener_staub)
    reward_summary: dict[str, Any] = {
        "anzahl": neue_anzahl,
        "designs": [{"karte": f.belohnung.karte, "nummer": int(f.belohnung.nummer)}
                    for f in ergebnis.vergeben if f.art == "design"],
        "staub_einlader": ergebnis.staub,
        "staub_eingeladener": eingeladener_staub,
    }

    return {
        "inviter_id": inviter_id,
        "invitee_id": invitee_id,
        "reward_summary": reward_summary,
    }
