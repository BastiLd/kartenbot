from __future__ import annotations

import discord
from discord import app_commands

from botcommands import design_admin, level_admin
from botcore.facades import AdminFacade
from botcore.messages import join_lines_within
from services.card_grant import grant_cards_to_users
from services.card_variants import exact_variant_names_with_amounts


def register_admin_commands(bot, module: AdminFacade) -> dict[str, object]:
    # Admin-Befehle sind in Discord versteckt (default_permissions): Wer das
    # Recht nicht hat, sieht sie nicht. Das ist nur Komfort \u2014 die Pr\u00fcfungen im
    # Befehl selbst (is_admin, is_config_admin, require_owner_or_dev) bleiben.
    configure_group = app_commands.Group(
        name="konfigurieren",
        description="Nur f\u00fcr Admins!!!",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    def _target_label(guild: discord.Guild | None, user_id: int) -> str:
        member = guild.get_member(int(user_id)) if guild is not None else None
        return member.mention if member is not None else f"`{int(user_id)}`"

    def _target_summary(guild: discord.Guild | None, user_ids: list[int]) -> str:
        if not user_ids:
            return "niemanden"
        if len(user_ids) <= 5:
            return ", ".join(_target_label(guild, user_id) for user_id in user_ids)
        return f"{len(user_ids)} Nutzer"

    async def _select_target_user_ids(
        interaction: discord.Interaction,
        *,
        placeholder: str,
        item_label: str,
        forced_mode: str | None = None,
    ) -> list[int] | None:
        if interaction.guild is None:
            return None
        if forced_mode in {"single", "multi"}:
            mode_value = forced_mode
        else:
            mode_view = module.SingleMultiModeView(interaction.user.id, placeholder=placeholder)
            await interaction.followup.send("W\u00e4hle den Modus:", view=mode_view, ephemeral=True)
            await mode_view.wait()
            if not mode_view.value:
                return None
            mode_value = mode_view.value
        if mode_value == "single":
            user_select_view = module.AdminUserSelectView(interaction.user.id, interaction.guild)
            await interaction.followup.send("W\u00e4hle den Ziel-Nutzer:", view=user_select_view, ephemeral=True)
            await user_select_view.wait()
            if not user_select_view.value:
                return None
            return [int(user_select_view.value)]

        multi_view = module.DustMultiUserSelectView(interaction.user.id, interaction.guild, item_label=item_label)
        multi_message = await interaction.followup.send(
            content=multi_view._content(),
            embed=multi_view._summary_embed(),
            view=multi_view,
            ephemeral=True,
            wait=True,
        )
        multi_view.bind_message(multi_message)
        await multi_view.wait()
        if not multi_view.value:
            return None
        return [int(user_id) for user_id in multi_view.value]

    async def _select_exact_card_name(
        interaction: discord.Interaction,
        *,
        requester_id: int,
        include_infinitydust: bool = False,
    ) -> str | None:
        if include_infinitydust:
            card_select_view = module.GiveCardSelectView(requester_id, requester_id)
            prompt = "W\u00e4hle eine Karte oder Infinitydust:"
        else:
            card_select_view = module.CardSelectPagerView(requester_id, module.karten)
            prompt = "W\u00e4hle einen Helden:"
        await interaction.followup.send(prompt, view=card_select_view, ephemeral=True)
        await card_select_view.wait()
        if not card_select_view.value:
            return None
        selected_value = str(card_select_view.value or "").strip()
        if include_infinitydust and selected_value == "infinitydust":
            return selected_value
        if module.card_has_multiple_variants(selected_value, cards=module.karten):
            variant_rows = [
                (variant_name, 1)
                for variant_name in module.variant_names_for_base(selected_value, cards=module.karten)
            ]
            variant_view = module.CardVariantSelectView(
                requester_id,
                selected_value,
                variant_rows,
                placeholder=f"W\u00e4hle den Style f\u00fcr {selected_value}...",
            )
            await interaction.followup.send(
                f"W\u00e4hle den Style f\u00fcr **{selected_value}**:",
                view=variant_view,
                ephemeral=True,
            )
            await variant_view.wait()
            return str(variant_view.value or "").strip() or None
        return module.default_variant_name_for_base(selected_value, cards=module.karten)

    @bot.tree.command(name="kanal-freigeben", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def add_channel_shortcut(interaction: discord.Interaction):
        if not await module.is_config_admin(interaction):
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        if not interaction.guild_id or not interaction.channel_id:
            await module._send_ephemeral(
                interaction,
                content="\u274c Dieser Command funktioniert nur in einem Server-Kanal.",
            )
            return
        async with module.db_context() as db:
            await db.execute(
                "INSERT OR IGNORE INTO guild_allowed_channels (guild_id, channel_id) VALUES (?, ?)",
                (interaction.guild_id, interaction.channel_id),
            )
            await db.commit()
        await module._send_with_visibility(
            interaction,
            visibility_key,
            content=f"\u2705 Hinzugef\u00fcgt: {getattr(interaction.channel, "mention", "#unbekannt")}",
        )

    @configure_group.command(name="hinzufügen", description="Nur f\u00fcr Admins!!!")
    async def configure_add(interaction: discord.Interaction):
        if not await module.is_config_admin(interaction):
            await interaction.response.send_message("\u274c Keine Berechtigung.", ephemeral=True)
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        async with module.db_context() as db:
            await db.execute(
                "INSERT OR IGNORE INTO guild_allowed_channels (guild_id, channel_id) VALUES (?, ?)",
                (interaction.guild_id, interaction.channel_id),
            )
            await db.commit()
        await module._send_with_visibility(
            interaction,
            visibility_key,
            content=f"\u2705 Hinzugef\u00fcgt: {getattr(interaction.channel, "mention", "#unbekannt")}",
        )

    @configure_group.command(name="entfernen", description="Nur f\u00fcr Admins!!!")
    async def configure_remove(interaction: discord.Interaction):
        if not await module.is_config_admin(interaction):
            await interaction.response.send_message("\u274c Keine Berechtigung.", ephemeral=True)
            return
        await module.send_configure_remove(interaction)

    @configure_group.command(name="liste", description="Nur f\u00fcr Admins!!!")
    async def configure_list(interaction: discord.Interaction):
        if not await module.is_config_admin(interaction):
            await interaction.response.send_message("\u274c Keine Berechtigung.", ephemeral=True)
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        async with module.db_context() as db:
            cursor = await db.execute(
                "SELECT channel_id FROM guild_allowed_channels WHERE guild_id = ?",
                (interaction.guild_id,),
            )
            rows = await cursor.fetchall()
        if not rows:
            await module._send_with_visibility(
                interaction,
                visibility_key,
                content="\u2139\ufe0f Es sind noch keine Kan\u00e4le erlaubt. Nutze `/konfigurieren hinzufügen` im gew\u00fcnschten Kanal.",
            )
            return
        mentions = "\n".join(f"- <#{row[0]}>" for row in rows)
        await module._send_with_visibility(
            interaction,
            visibility_key,
            content=f"\u2705 Erlaubte Kan\u00e4le:\n{mentions}",
        )

    bot.tree.add_command(configure_group)

    @bot.tree.command(name="intro-zurücksetzen", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def reset_intro(interaction: discord.Interaction):
        if not await module.is_admin(interaction):
            await interaction.response.send_message("\u274c Keine Berechtigung.", ephemeral=True)
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        await module.send_reset_intro(interaction, visibility_key=visibility_key)

    @bot.tree.command(name="sammlung-ansehen", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def vaultlook(interaction: discord.Interaction):
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        visibility = (
            await module.get_message_visibility(interaction.guild_id, visibility_key)
            if visibility_key
            else module.VISIBILITY_PRIVATE
        )
        ephemeral = visibility != module.VISIBILITY_PUBLIC
        await interaction.response.defer(ephemeral=ephemeral)
        if not await module.is_admin(interaction):
            await interaction.followup.send(
                "\u274c Du hast keine Berechtigung f\u00fcr diesen Command! Nur Admins k\u00f6nnen in andere Vaults schauen.",
                ephemeral=True,
            )
            return

        view = module.AdminUserSelectView(interaction.user.id, interaction.guild)
        await interaction.followup.send(
            "W\u00e4hle einen User, dessen Vault du ansehen m\u00f6chtest:",
            view=view,
            ephemeral=ephemeral,
        )
        await view.wait()

        if not view.value:
            await interaction.followup.send("\u23f0 Keine Auswahl getroffen. Abgebrochen.", ephemeral=ephemeral)
            return

        target_user_id = int(view.value)
        guild = interaction.guild
        if guild is None:
            await interaction.followup.send("\u274c Dieser Command funktioniert nur auf einem Server.", ephemeral=True)
            return
        target_user = guild.get_member(target_user_id)
        if not target_user:
            await interaction.followup.send("\u274c Nutzer nicht gefunden!", ephemeral=True)
            return

        await module.send_vaultlook(
            interaction,
            target_user_id,
            target_user.display_name,
            visibility_key=visibility_key,
        )

    @bot.tree.command(name="test-bericht", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def test_bericht(interaction: discord.Interaction):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("\u274c Du hast keine Berechtigung.", ephemeral=True)
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        await module._send_ephemeral(interaction, content="\U0001F50D Sammle verf\u00fcgbare Commands...")
        await module.send_test_report(interaction, visibility_key=visibility_key)

    @bot.tree.command(name="karte-geben", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(modus="Single f\u00fcr einen Nutzer oder Multi f\u00fcr mehrere Nutzer")
    @app_commands.choices(
        modus=[
            app_commands.Choice(name="single", value="single"),
            app_commands.Choice(name="multi", value="multi"),
        ]
    )
    async def give(interaction: discord.Interaction, modus: str):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message(
                "\u274c Du hast keine Berechtigung f\u00fcr diesen Command! Nur Admins/Owner k\u00f6nnen Karten geben.",
                ephemeral=True,
            )
            return
        if interaction.guild is None:
            await interaction.response.send_message(
                "\u274c Dieser Command funktioniert nur auf einem Server.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)

        mode_value = str(modus or "").strip().lower()
        if mode_value not in {"single", "multi"}:
            await interaction.followup.send(
                "\u274c Ung\u00fcltiger Modus. Nutze `single` oder `multi`.",
                ephemeral=True,
            )
            return

        visibility_key = module.command_visibility_key_for_interaction(interaction)

        # 1) Nutzer-Auswahl
        target_user_ids: list[int] = []
        if mode_value == "single":
            user_select_view = module.AdminUserSelectView(interaction.user.id, interaction.guild)
            await interaction.followup.send(
                content="W\u00e4hle den Nutzer, dem du Karten geben m\u00f6chtest:",
                view=user_select_view,
                ephemeral=True,
            )
            await user_select_view.wait()
            if not user_select_view.value:
                await interaction.followup.send(
                    "\u23f0 Keine Auswahl getroffen. Abgebrochen.", ephemeral=True
                )
                return
            target_user_ids = [int(user_select_view.value)]
        else:
            multi_view = module.DustMultiUserSelectView(
                interaction.user.id, interaction.guild, item_label="Karten"
            )
            multi_message = await interaction.followup.send(
                content=multi_view._content(),
                embed=multi_view._summary_embed(),
                view=multi_view,
                ephemeral=True,
                wait=True,
            )
            multi_view.bind_message(multi_message)
            await multi_view.wait()
            if not multi_view.value:
                await interaction.followup.send(
                    "\u23f0 Keine Nutzer gew\u00e4hlt. Abgebrochen.", ephemeral=True
                )
                return
            target_user_ids = [int(user_id) for user_id in multi_view.value]

        # 2) Karten-Auswahl (mehrfach m\u00f6glich, mit Status/Fertig/Neustart)
        multi_card_view = module.MultiCardSelectView(
            interaction.user.id, target_user_ids, interaction.guild
        )
        card_message = await interaction.followup.send(
            content=multi_card_view.content_text(),
            view=multi_card_view,
            ephemeral=True,
            wait=True,
        )
        multi_card_view.bind_message(card_message)
        await multi_card_view.wait()
        if not multi_card_view.value:
            await interaction.followup.send(
                "\u23f0 Keine Karten gew\u00e4hlt. Abgebrochen.", ephemeral=True
            )
            return
        selected_card_names: list[str] = list(multi_card_view.value)

        # 3) Bestätigung im Multi-Mode
        if mode_value == "multi":
            confirm_view = module.GiveCardConfirmView(interaction.user.id)
            target_lines: list[str] = []
            for user_id in target_user_ids[:25]:
                member = interaction.guild.get_member(user_id)
                target_lines.append(member.mention if member else f"<@{user_id}>")
            if len(target_user_ids) > 25:
                target_lines.append(f"... und {len(target_user_ids) - 25} weitere")
            cards_text = "\n".join(f"- **{name}**" for name in selected_card_names)
            confirm_embed = discord.Embed(
                title="\U0001F4DD Bestätigung: Karten verteilen",
                description=(
                    f"**Empf\u00e4nger ({len(target_user_ids)}):**\n"
                    + "\n".join(target_lines)
                ),
                color=0xF1C40F,
            )
            confirm_embed.add_field(
                name=f"Karten ({len(selected_card_names)})",
                value=cards_text[:1024],
                inline=False,
            )
            confirm_embed.set_footer(text="Mit ✅ jetzt verteilen, ❌ abbrechen.")
            await interaction.followup.send(
                embed=confirm_embed,
                view=confirm_view,
                ephemeral=True,
            )
            await confirm_view.wait()
            if confirm_view.value is not True:
                if confirm_view.value is None:
                    await interaction.followup.send(
                        "\u23f0 Zeit abgelaufen. Vergabe abgebrochen.", ephemeral=True
                    )
                return

        # 4) Karten verteilen — drei Buckets pro Nutzer:
        #    added (Erfolg), skipped (bereits vorhanden), failed (Fehler / unbekannt)
        summary = await grant_cards_to_users(
            target_user_ids=target_user_ids,
            card_names=selected_card_names,
            add_card=module.add_exact_card_variant_once,
            is_card_known=lambda name: module._card_by_name_local(name) is not None,
        )
        per_user_added: dict[int, list[str]] = {
            user_id: summary.per_user_added(user_id) for user_id in target_user_ids
        }
        per_user_skipped: dict[int, list[str]] = {
            user_id: summary.per_user_skipped(user_id) for user_id in target_user_ids
        }
        per_user_failed: dict[int, list[str]] = {
            user_id: summary.per_user_failed(user_id) for user_id in target_user_ids
        }

        # 5) Ergebnis-Embed (öffentlich gemäß visibility)
        total_added = summary.total_added
        total_skipped = summary.total_skipped
        total_failed = summary.total_failed
        if total_failed > 0:
            embed_color = 0xE74C3C
        elif total_added > 0:
            embed_color = 0x2ECC71
        else:
            embed_color = 0xE67E22
        result_embed = discord.Embed(
            title="\U0001F381 Karten vergeben",
            description=(
                f"{interaction.user.mention} hat **{len(selected_card_names)} Karte(n)** "
                f"an **{len(target_user_ids)} Nutzer** verteilt."
            ),
            color=embed_color,
        )
        result_lines: list[str] = []
        for user_id in target_user_ids:
            member = interaction.guild.get_member(user_id)
            mention = member.mention if member else f"<@{user_id}>"
            added_names = per_user_added.get(user_id, [])
            skipped_names = per_user_skipped.get(user_id, [])
            failed_names = per_user_failed.get(user_id, [])
            parts: list[str] = []
            if added_names:
                parts.append("\u2705 hinzugef\u00fcgt: " + ", ".join(added_names))
            if skipped_names:
                parts.append("\u26a0\ufe0f bereits vorhanden: " + ", ".join(skipped_names))
            if failed_names:
                parts.append("\u274c fehlgeschlagen: " + ", ".join(failed_names))
            line = f"{mention} \u2014 " + (" | ".join(parts) if parts else "_keine \u00c4nderung_")
            result_lines.append(line)
        result_embed.description += (
            f"\n\n**Übersicht (✅ {total_added} · ⚠️ {total_skipped} · ❌ {total_failed})**\n"
            + join_lines_within(result_lines, 3800)
        )
        # Bei Single-User + genau 1 Karte: Karte mit Bild zeigen
        if len(target_user_ids) == 1 and len(selected_card_names) == 1:
            single_card_name = selected_card_names[0]
            selected_card = await module.get_karte_by_name(single_card_name)
            if selected_card and selected_card.get("bild"):
                result_embed.set_image(url=str(selected_card["bild"]))
            rarity_color = (
                module._card_rarity_color(selected_card)
                if selected_card
                else module._card_rarity_color(module._card_by_name_local(single_card_name))
            )
            if rarity_color is not None:
                result_embed.color = rarity_color
        await module._send_with_visibility(interaction, visibility_key, embed=result_embed)

    @bot.tree.command(name="dust", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(modus="Single f\u00fcr einen Nutzer oder Multi f\u00fcr mehrere Nutzer")
    @app_commands.choices(
        modus=[
            app_commands.Choice(name="single", value="single"),
            app_commands.Choice(name="multi", value="multi"),
        ]
    )
    async def dust(interaction: discord.Interaction, modus: str):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message(
                "\u274c Du hast keine Berechtigung f\u00fcr diesen Command! Nur Admins/Owner k\u00f6nnen Infinitydust vergeben.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        await module.run_dust_command_flow(interaction, mode=modus, remove=False)

    @bot.tree.command(name="l\u00f6dust", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(modus="Single f\u00fcr einen Nutzer oder Multi f\u00fcr mehrere Nutzer")
    @app_commands.choices(
        modus=[
            app_commands.Choice(name="single", value="single"),
            app_commands.Choice(name="multi", value="multi"),
        ]
    )
    async def loedust(interaction: discord.Interaction, modus: str):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message(
                "\u274c Du hast keine Berechtigung f\u00fcr diesen Command! Nur Admins/Owner k\u00f6nnen Infinitydust entfernen.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        await module.run_dust_command_flow(interaction, mode=modus, remove=True)

    @bot.tree.command(name="invite-limit", description="Nur f\u00fcr Admins: Invite-Altersgrenze in Tagen setzen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(tage="Maximales Server-Alter des Eingeladenen in Tagen")
    async def invite_limit(interaction: discord.Interaction, tage: int):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("\u274c Du hast keine Berechtigung.", ephemeral=True)
            return
        if tage < 0:
            await interaction.response.send_message("\u274c Tage muss 0 oder gr\u00f6\u00dfer sein.", ephemeral=True)
            return
        saved_days = await module.set_invite_max_member_age_days(tage)
        await interaction.response.send_message(
            f"\u2705 Invite-Altersgrenze auf **{saved_days} Tage** gesetzt.",
            ephemeral=True,
        )

    @bot.tree.command(name="op-verwaltung", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def give_op(interaction: discord.Interaction):
        if not await module.is_channel_allowed(interaction):
            return
        if interaction.guild is None:
            await module._send_ephemeral(interaction, content="Dieser Command ist nur in Servern verf\u00fcgbar.")
            return
        if not await module.is_admin(interaction):
            await module._send_ephemeral(
                interaction,
                content="\u274c Du hast keine Berechtigung f\u00fcr diesen Command. Nur Admins k\u00f6nnen `/op-verwaltung` nutzen.",
            )
            return

        action_view = module.GiveOpActionView(interaction.user.id)
        await module._send_ephemeral(
            interaction,
            content=(
                "W\u00e4hle eine Aktion:\n"
                "- `card give user:<id> card:<name>`\n"
                "- `card remove user:<id> card:<name>`\n"
                "- `card give-group user:<id> rarity:common`\n"
                "- `card remove-group user:<id> rarity:common`\n"
                "- `ad user`"
            ),
            view=action_view,
        )
        await action_view.wait()
        action = action_view.value
        if not action:
            await interaction.followup.send("\u23f0 Keine Aktion gew\u00e4hlt. Abgebrochen.", ephemeral=True)
            return

        selected_user_ids: list[int] = []
        if action in {"group_give", "group_remove", "add_user", "remove_user"}:
            user_select_view = module.AdminUserSelectView(interaction.user.id, interaction.guild)
            await interaction.followup.send("W\u00e4hle den Ziel-Nutzer:", view=user_select_view, ephemeral=True)
            await user_select_view.wait()
            if not user_select_view.value:
                await interaction.followup.send("\u23f0 Keine Nutzer-Auswahl. Abgebrochen.", ephemeral=True)
                return
            target_user_id = int(user_select_view.value)
            selected_user_ids = [target_user_id]
            target_name = _target_label(interaction.guild, target_user_id)
        elif action in {"card_give", "card_remove", "card_give_solo", "card_give_multi"}:
            forced_mode = None
            if action == "card_give_solo":
                forced_mode = "single"
            elif action == "card_give_multi":
                forced_mode = "multi"
            selected_user_ids = await _select_target_user_ids(
                interaction,
                placeholder="W\u00e4hle Single oder Multi...",
                item_label="Karten",
                forced_mode=forced_mode,
            ) or []
            if not selected_user_ids:
                await interaction.followup.send("\u23f0 Keine Nutzer-Auswahl. Abgebrochen.", ephemeral=True)
                return
            target_user_id = selected_user_ids[0]
            target_name = _target_summary(interaction.guild, selected_user_ids)
        else:
            target_user_id = 0
            target_name = ""

        if action in {"card_give", "card_give_solo", "card_give_multi"}:
            # Multi-Karten-Auswahl – identisch zu /karte-geben
            multi_card_view = module.MultiCardSelectView(
                interaction.user.id, selected_user_ids, interaction.guild
            )
            card_message = await interaction.followup.send(
                content=multi_card_view.content_text(),
                view=multi_card_view,
                ephemeral=True,
                wait=True,
            )
            multi_card_view.bind_message(card_message)
            await multi_card_view.wait()
            if not multi_card_view.value:
                await interaction.followup.send("\u23f0 Keine Karten gewählt. Abgebrochen.", ephemeral=True)
                return
            selected_card_names: list[str] = list(multi_card_view.value)

            # Bestätigung bei mehreren Nutzern
            if len(selected_user_ids) > 1:
                confirm_view = module.GiveCardConfirmView(interaction.user.id)
                target_lines: list[str] = []
                for uid in selected_user_ids[:25]:
                    member = interaction.guild.get_member(uid)
                    target_lines.append(member.mention if member else f"<@{uid}>")
                if len(selected_user_ids) > 25:
                    target_lines.append(f"... und {len(selected_user_ids) - 25} weitere")
                cards_text = "\n".join(f"- **{n}**" for n in selected_card_names)
                confirm_embed = discord.Embed(
                    title="\U0001F4DD Bestätigung: Karten verteilen",
                    description=(
                        f"**Empfänger ({len(selected_user_ids)}):**\n"
                        + "\n".join(target_lines)
                    ),
                    color=0xF1C40F,
                )
                confirm_embed.add_field(
                    name=f"Karten ({len(selected_card_names)})",
                    value=cards_text[:1024],
                    inline=False,
                )
                confirm_embed.set_footer(text="Mit ✅ jetzt verteilen, ❌ abbrechen.")
                await interaction.followup.send(embed=confirm_embed, view=confirm_view, ephemeral=True)
                await confirm_view.wait()
                if confirm_view.value is not True:
                    if confirm_view.value is None:
                        await interaction.followup.send("\u23f0 Zeit abgelaufen. Vergabe abgebrochen.", ephemeral=True)
                    return

            # Je Nutzer zählen: Wer drei Karten bekommt und zwei schon hatte, steht sonst als
            # „3 Karten gegeben“ UND „bereits vorhanden“ da.
            summary = await grant_cards_to_users(
                target_user_ids=selected_user_ids,
                card_names=selected_card_names,
                add_card=module.add_exact_card_variant_once,
                is_card_known=lambda name: module._card_by_name_local(name) is not None,
            )
            summary_lines: list[str] = []
            for current_user_id in selected_user_ids:
                parts = [f"✅ {len(summary.per_user_added(current_user_id))} neu"]
                if summary.per_user_skipped(current_user_id):
                    parts.append(f"⚠️ {len(summary.per_user_skipped(current_user_id))} schon vorhanden")
                if summary.per_user_failed(current_user_id):
                    parts.append(f"❌ {len(summary.per_user_failed(current_user_id))} fehlgeschlagen")
                summary_lines.append(f"{_target_label(interaction.guild, current_user_id)}: " + " · ".join(parts))
            await interaction.followup.send(join_lines_within(summary_lines, 1900), ephemeral=True)
            return

        if action == "card_remove":
            card_name = await _select_exact_card_name(interaction, requester_id=interaction.user.id)
            if not card_name:
                await interaction.followup.send("\u23f0 Keine Karte gew\u00e4hlt. Abgebrochen.", ephemeral=True)
                return
            removed_user_ids: list[int] = []
            missing_user_ids: list[int] = []
            for current_user_id in selected_user_ids:
                if not await module.has_exact_card_variant(current_user_id, card_name):
                    missing_user_ids.append(current_user_id)
                    continue
                await module.remove_karte_amount(current_user_id, card_name, 1)
                removed_user_ids.append(current_user_id)
            remove_summary_lines: list[str] = []
            if removed_user_ids:
                remove_summary_lines.append(f"\u2705 `{card_name}` entfernt bei {_target_summary(interaction.guild, removed_user_ids)}.")
            if missing_user_ids:
                remove_summary_lines.append(f"\u26a0\ufe0f Nicht vorhanden bei {_target_summary(interaction.guild, missing_user_ids)}.")
            await interaction.followup.send(
                "\n".join(remove_summary_lines) or "\u26a0\ufe0f Keine \u00c4nderungen durchgef\u00fchrt.",
                ephemeral=True,
            )
            return

        if action in {"group_give", "group_remove"}:
            grouped_cards = module._cards_by_rarity_group()
            rarity_keys = sorted(grouped_cards.keys())
            rarity_view = module.GiveOpRaritySelectView(interaction.user.id, rarity_keys)
            await interaction.followup.send(
                "W\u00e4hle die Karten-Gruppe (Seltenheit):",
                view=rarity_view,
                ephemeral=True,
            )
            await rarity_view.wait()
            rarity_key = rarity_view.value
            if not rarity_key:
                await interaction.followup.send(
                    "\u23f0 Keine Gruppe gew\u00e4hlt. Abgebrochen.",
                    ephemeral=True,
                )
                return
            cards_for_group = grouped_cards.get(rarity_key, [])
            if not cards_for_group:
                await interaction.followup.send(
                    "\u274c F\u00fcr diese Gruppe wurden keine Karten gefunden.",
                    ephemeral=True,
                )
                return

            group_label = module._rarity_label_from_key(rarity_key)
            card_names = [name for card in cards_for_group if (name := str(card.get("name", "")).strip())]
            if action == "group_give":
                added = 0
                for card_name in card_names:
                    if await module.add_exact_card_variant_once(target_user_id, card_name):
                        added += 1
                await interaction.followup.send(
                    f"\u2705 {target_name}: {added} neue Karte(n) aus `{group_label}` erhalten, "
                    f"{len(card_names) - added} waren schon da.",
                    ephemeral=True,
                )
                return

            # Im Besitz steht der Style (Standard_Iron-Man), in der Gruppe nur der Held (Iron-Man).
            owned_rows = await module.get_user_karten(target_user_id)
            owned = {
                name: amount
                for card_name in card_names
                for name, amount in exact_variant_names_with_amounts(owned_rows, card_name, cards=module.karten)
            }
            affected = list(owned)
            if not affected:
                await interaction.followup.send(
                    f"\u2139\ufe0f {target_name} hat keine Karten aus `{group_label}`.", ephemeral=True
                )
                return
            confirm_view = module.GiveConfirmView(
                interaction.user.id, confirm_label="🗑️ Jetzt entfernen", confirmed_text="✅ Bestätigt – entferne..."
            )
            await interaction.followup.send(
                join_lines_within(
                    [f"**{len(affected)} Karte(n)** von {target_name} aus `{group_label}` entfernen (je 1x)?",
                     *(f"- {name} (hat {owned[name]}x)" for name in affected)],
                    1900,
                ),
                view=confirm_view,
                ephemeral=True,
            )
            await confirm_view.wait()
            if confirm_view.value is not True:
                if confirm_view.value is None:
                    await interaction.followup.send("\u23f0 Zeit abgelaufen. Nichts entfernt.", ephemeral=True)
                return
            for card_name in affected:
                await module.remove_karte_amount(target_user_id, card_name, 1)
            await interaction.followup.send(
                f"\u2705 {target_name}: {len(affected)} Karte(n) aus `{group_label}` entfernt.",
                ephemeral=True,
            )
            return

        if action == "add_user":
            await module.add_give_op_user(interaction.guild.id, target_user_id)
            await interaction.followup.send(
                f"\u2705 {target_name} darf jetzt `/op-verwaltung` nutzen.",
                ephemeral=True,
            )
            return

        if action == "remove_user":
            await module.remove_give_op_user(interaction.guild.id, target_user_id)
            await interaction.followup.send(
                f"\u2705 {target_name} wurde aus `/op-verwaltung` entfernt.",
                ephemeral=True,
            )
            return

        if action in {"add_role", "remove_role"}:
            role_select_view = module.GiveOpRoleSelectView(interaction.user.id)
            await interaction.followup.send("W\u00e4hle die Rolle:", view=role_select_view, ephemeral=True)
            await role_select_view.wait()
            selected_role_id = role_select_view.value
            if not selected_role_id:
                await interaction.followup.send(
                    "\u23f0 Keine Rolle gew\u00e4hlt. Abgebrochen.",
                    ephemeral=True,
                )
                return
            role_obj = interaction.guild.get_role(selected_role_id)
            role_name = role_obj.mention if role_obj else f"`{selected_role_id}`"
            if action == "add_role":
                await module.add_give_op_role(interaction.guild.id, selected_role_id)
                await interaction.followup.send(
                    f"\u2705 Rolle {role_name} darf jetzt `/op-verwaltung` nutzen.",
                    ephemeral=True,
                )
                return
            await module.remove_give_op_role(interaction.guild.id, selected_role_id)
            await interaction.followup.send(
                f"\u2705 Rolle {role_name} wurde aus `/op-verwaltung` entfernt.",
                ephemeral=True,
            )
            return

        await interaction.followup.send("\u274c Unbekannte Aktion. Abgebrochen.", ephemeral=True)

    @bot.tree.command(name="entwicklerpanel", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def panel(interaction: discord.Interaction):
        if not await module.require_owner_or_dev(interaction):
            return
        if not await module.is_channel_allowed(interaction):
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        embed = discord.Embed(title="Panel", description="Hauptmenü")
        await module._send_with_visibility(
            interaction,
            visibility_key,
            embed=embed,
            view=module.PanelHomeView(interaction.user.id),
        )

    balance_group = app_commands.Group(
        name="statistik",
        description="Balance-Statistiken",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    @balance_group.command(name="balance", description="Zeigt Balance-Statistiken")
    async def balance_stats(interaction: discord.Interaction):
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        await module.send_balance_stats(interaction, visibility_key=visibility_key)

    bot.tree.add_command(balance_group)

    @bot.tree.command(name="bot-status", description="Nur f\u00fcr Admins!!!")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def bot_status(interaction: discord.Interaction):
        if not await module.require_owner_or_dev(interaction):
            return
        if not await module.is_channel_allowed(interaction):
            return
        visibility_key = module.command_visibility_key_for_interaction(interaction)
        await module.send_bot_status(interaction, visibility_key=visibility_key)

    # Alternative Designs vergeben/wegnehmen. In Discord nur für Administratoren
    # sichtbar (default_permissions) — geprüft wird trotzdem mit is_admin.
    @bot.tree.command(name="design-geben", description="Nur für Admins: ein Karten-Design freischalten")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(mitglied="Wer bekommt das Design?", karte="Welche Karte?", design="Welches Design?")
    @app_commands.choices(design=design_admin.design_auswahl())
    async def design_geben(interaction: discord.Interaction, mitglied: discord.Member, karte: str, design: int):
        if not await module.is_channel_allowed(interaction):
            return
        await design_admin.ausfuehren(interaction, module, mitglied, karte, design)

    @bot.tree.command(name="design-entziehen", description="Nur für Admins: ein Karten-Design wegnehmen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(mitglied="Wem wird das Design weggenommen?", karte="Welche Karte?", design="Welches Design?")
    @app_commands.choices(design=design_admin.design_auswahl())
    async def design_entziehen(interaction: discord.Interaction, mitglied: discord.Member, karte: str, design: int):
        if not await module.is_channel_allowed(interaction):
            return
        await design_admin.ausfuehren(interaction, module, mitglied, karte, design, entziehen=True)

    @design_geben.autocomplete("karte")
    @design_entziehen.autocomplete("karte")
    async def _design_karte_vorschlaege(interaction: discord.Interaction, current: str):
        return design_admin.karten_vorschlaege(current)

    # --- Level-Einrichtung (Plan 2). Nichts davon vergibt Rollen; der Bot
    # liest sie nur. Solange level.aktiv aus ist, passiert ausserdem nichts.
    @bot.tree.command(name="level-einrichten",
                      description="Nur für Admins: Level-Rollen automatisch zuordnen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def level_einrichten(interaction: discord.Interaction):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        await level_admin.einrichten(interaction, interaction_checker=module.is_channel_allowed)

    @bot.tree.command(name="level-rolle",
                      description="Nur für Admins: eine Level-Rolle von Hand zuordnen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(level="Welche Stufe?", rolle="Welche Rolle? Leer lassen = Zuordnung entfernen")
    @app_commands.choices(level=[
        app_commands.Choice(name=text, value=wert) for text, wert in level_admin.stufen_auswahl()
    ])
    async def level_rolle(interaction: discord.Interaction, level: int,
                          rolle: discord.Role | None = None):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        await level_admin.rolle_setzen(interaction, level, rolle)

    @bot.tree.command(name="level-kanal",
                      description="Nur für Admins: Kanal für Level-Meldungen festlegen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    @app_commands.describe(kanal="In welchem Kanal sollen die Meldungen erscheinen?")
    async def level_kanal(interaction: discord.Interaction, kanal: discord.TextChannel):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        await level_admin.kanal_setzen(interaction, kanal)

    @bot.tree.command(name="level-vorschau",
                      description="Nur für Admins: zeigt, wer was bekäme (ändert nichts)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def level_vorschau(interaction: discord.Interaction):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        await level_admin.vorschau(interaction, interaction_checker=module.is_channel_allowed)

    @bot.tree.command(name="level-offen",
                      description="Nur für Admins: offene Rückfragen zu verlorenen Level-Rollen")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def level_offen(interaction: discord.Interaction):
        if not await module.is_channel_allowed(interaction):
            return
        if not await module.is_admin(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        await module.send_level_offen(interaction)

    return {
        "level_offen": level_offen,
        "level_vorschau": level_vorschau,
        "level_einrichten": level_einrichten,
        "level_rolle": level_rolle,
        "level_kanal": level_kanal,
        "design_geben": design_geben,
        "design_entziehen": design_entziehen,
        "configure_group": configure_group,
        "add_channel_shortcut": add_channel_shortcut,
        "configure_add": configure_add,
        "configure_remove": configure_remove,
        "configure_list": configure_list,
        "reset_intro": reset_intro,
        "vaultlook": vaultlook,
        "test_bericht": test_bericht,
        "give": give,
        "dust": dust,
        "loedust": loedust,
        "invite_limit": invite_limit,
        "give_op": give_op,
        "panel": panel,
        "BALANCE_GROUP": balance_group,
        "balance_stats": balance_stats,
        "bot_status": bot_status,
    }
