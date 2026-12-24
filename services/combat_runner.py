from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

import botcore.ohne_pyc  # noqa: F401  muss vor "import bot" stehen
import bot as bot_module
from services import battle_state
from services.battle_types import CardData


PLAYER_ONE_ID = 1
PLAYER_TWO_ID = 2


@dataclass(slots=True)
class CombatStepResult:
    actor_id: int
    defender_id: int
    attack_index: int | None
    attack_name: str
    damage: int
    attacker_hp: int
    defender_hp: int
    winner_id: int | None = None
    loser_id: int | None = None
    skipped: bool = False
    events: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AttackSelection:
    attack_index: int
    attack: dict[str, Any]
    base_damage: object
    attack_name: str
    is_reload_action: bool
    is_forced_landing: bool
    standard_index: int
    defender_id: int
    last_enemy_special_entry: dict[str, object] | None
    reset_cooldown_index: int | None


class CombatRunner(bot_module.BattleMechanicsMixin):
    """Rechnet Kämpfe ohne Discord durch, für Kartentestläufe und KI-Kämpfe.

    Treffer und Fähigkeiten kommen aus demselben Mixin wie im echten Kampf. Früher
    stand hier eine eigene Kopie, die unbemerkt abwich und Siegquoten verfälschte.
    """

    def __init__(
        self,
        player_one_card: CardData,
        player_two_card: CardData,
        *,
        starter_id: int = PLAYER_ONE_ID,
        debug: bool = False,
    ) -> None:
        self.player1_id = PLAYER_ONE_ID
        self.player2_id = PLAYER_TWO_ID
        self.player1_card: CardData = copy.deepcopy(player_one_card)
        self.player2_card: CardData = copy.deepcopy(player_two_card)
        self.current_turn = self.player1_id if starter_id != self.player2_id else self.player2_id
        self.debug = bool(debug)

        base_hp_one = int(self.player1_card.get("hp", 100) or 100)
        base_hp_two = int(self.player2_card.get("hp", 100) or 100)
        self._hp_by_player = {
            self.player1_id: base_hp_one,
            self.player2_id: base_hp_two,
        }
        self._max_hp_by_player = {
            self.player1_id: base_hp_one,
            self.player2_id: base_hp_two,
        }
        self._card_names_by_player = {
            self.player1_id: str(self.player1_card.get("name") or "Spieler 1"),
            self.player2_id: str(self.player2_card.get("name") or "Spieler 2"),
        }

        runtime_maps = battle_state.build_battle_runtime_maps((self.player1_id, self.player2_id))
        self.attack_cooldowns = runtime_maps["cooldowns_by_player"]
        self.active_effects = runtime_maps["active_effects"]
        self.confused_next_turn = runtime_maps["confused_next_turn"]
        self.manual_reload_needed = runtime_maps["manual_reload_needed"]
        self.stunned_next_turn = runtime_maps["stunned_next_turn"]
        self.special_lock_next_turn = runtime_maps["special_lock_next_turn"]
        self.blind_next_attack = runtime_maps["blind_next_attack"]
        self.pending_flat_bonus = runtime_maps["pending_flat_bonus"]
        self.pending_flat_bonus_uses = runtime_maps["pending_flat_bonus_uses"]
        self.pending_multiplier = runtime_maps["pending_multiplier"]
        self.pending_multiplier_uses = runtime_maps["pending_multiplier_uses"]
        self.force_max_next = runtime_maps["force_max_next"]
        self.guaranteed_hit_next = runtime_maps["guaranteed_hit_next"]
        self.incoming_modifiers = runtime_maps["incoming_modifiers"]
        self.outgoing_attack_modifiers = runtime_maps["outgoing_attack_modifiers"]
        self.absorbed_damage = runtime_maps["absorbed_damage"]
        self.delayed_defense_queue = runtime_maps["delayed_defense_queue"]
        self.airborne_pending_landing = runtime_maps["airborne_pending_landing"]
        self.last_special_attack = runtime_maps["last_special_attack"]
        self.round_counter = 0
        self._last_actor_id: int | None = None
        self._last_damage_roll_meta: dict[str, object] | None = None

    def _attacks_for(self, player_id: int) -> list[dict[str, Any]]:
        return self.attacks_for(player_id)

    def _cooldowns_for(self, player_id: int) -> dict[int, int]:
        return self.attack_cooldowns[player_id]

    def other_player(self, player_id: int) -> int:
        return self.player2_id if player_id == self.player1_id else self.player1_id

    def card_for(self, player_id: int) -> CardData:
        return self.player1_card if player_id == self.player1_id else self.player2_card

    def attacks_for(self, player_id: int) -> list[dict[str, Any]]:
        attacks = self.card_for(player_id).get("attacks", [])
        return [copy.deepcopy(attack) for attack in attacks[:4] if isinstance(attack, dict)]

    def is_attack_on_cooldown(self, player_id: int, attack_index: int) -> bool:
        return battle_state.is_attack_on_cooldown(self.attack_cooldowns[player_id], attack_index)

    def start_attack_cooldown(self, player_id: int, attack_index: int, turns: int = 2) -> None:
        battle_state.start_attack_cooldown(self.attack_cooldowns[player_id], attack_index, turns=turns)

    def reduce_cooldowns(self, player_id: int) -> None:
        if not bot_module._consume_cooldown_freeze(self.active_effects, player_id):
            battle_state.reduce_cooldowns(self.attack_cooldowns[player_id])

    def get_attack_max_damage(self, attack_damage: object, damage_buff: int = 0) -> int:
        return battle_state.get_attack_max_damage(attack_damage, damage_buff)

    def get_attack_min_damage(self, attack_damage: object, damage_buff: int = 0) -> int:
        return battle_state.get_attack_min_damage(attack_damage, damage_buff)

    def is_strong_attack(self, attack_damage: object, damage_buff: int = 0) -> bool:
        return battle_state.is_strong_attack(attack_damage, damage_buff)

    def preview_attack_selection(self, player_id: int, attack_index: int) -> AttackSelection:
        defender_id = self.other_player(player_id)
        attacks = self.attacks_for(player_id)
        pending_landing = self.airborne_pending_landing.get(player_id)
        forced_landing_attack: dict[str, object] | None = None
        if isinstance(pending_landing, dict):
            raw_attack = pending_landing.get("attack")
            if isinstance(raw_attack, dict):
                forced_landing_attack = copy.deepcopy(raw_attack)
        standard_idx = bot_module._standard_attack_index(attacks)

        if forced_landing_attack is not None:
            attack = forced_landing_attack
            base_damage = attack.get("damage", [20, 40])
            is_reload_action = False
            attack_name = str(attack.get("name") or "Landungsschlag")
            is_forced_landing = True
        else:
            if attack_index < 0 or attack_index >= len(attacks):
                raise IndexError(f"Invalid attack index {attack_index} for player {player_id}")
            attack = copy.deepcopy(attacks[attack_index])
            base_damage = attack.get("damage", [0, 0])
            is_reload_action = bool(attack.get("requires_reload") and self.is_reload_needed(player_id, attack_index))
            attack_name = str(attack.get("reload_name") or "Nachladen") if is_reload_action else str(attack.get("name") or "")
            is_forced_landing = False

        last_enemy_special_entry = self.last_special_attack.get(defender_id)
        attack_effect_types = {
            str(effect.get("type") or "").strip().lower()
            for effect in attack.get("effects", [])
            if isinstance(effect, dict)
        }

        reset_cooldown_index: int | None = None
        if (not is_forced_landing) and (not is_reload_action):
            if "reset_own_cooldown" in attack_effect_types:
                reset_cooldown_index = bot_module._pick_resettable_cooldown_index(
                    self.attack_cooldowns[player_id],
                    exclude_index=attack_index,
                )
            attack = self._with_copied_special([], defender_id=defender_id, attack=attack)
            base_damage = attack.get("damage", base_damage)

        return AttackSelection(
            attack_index=attack_index,
            attack=attack,
            base_damage=base_damage,
            attack_name=attack_name,
            is_reload_action=is_reload_action,
            is_forced_landing=is_forced_landing,
            standard_index=standard_idx,
            defender_id=defender_id,
            last_enemy_special_entry=copy.deepcopy(last_enemy_special_entry) if isinstance(last_enemy_special_entry, dict) else None,
            reset_cooldown_index=reset_cooldown_index,
        )

    def legal_attack_indices(self, player_id: int) -> list[int]:
        attacks = self.attacks_for(player_id)
        if not attacks:
            return []
        pending_landing = self.airborne_pending_landing.get(player_id)
        if isinstance(pending_landing, dict):
            return [bot_module._pending_landing_slot_index(pending_landing)]

        standard_idx = bot_module._standard_attack_index(attacks)
        legal: list[int] = []
        for attack_index, _attack in enumerate(attacks[:4]):
            if self.special_lock_next_turn.get(player_id, 0) > 0 and attack_index != standard_idx:
                continue
            if attack_index == standard_idx and bot_module._find_active_effect(self.active_effects, player_id, "standard_lock"):
                continue
            if self.is_attack_on_cooldown(player_id, attack_index):
                continue
            legal.append(attack_index)

        if legal:
            return legal

        fallback: list[int] = []
        for attack_index, _attack in enumerate(attacks[:4]):
            if self.special_lock_next_turn.get(player_id, 0) > 0 and attack_index != standard_idx:
                continue
            if attack_index == standard_idx and bot_module._find_active_effect(self.active_effects, player_id, "standard_lock"):
                continue
            fallback.append(attack_index)
        return fallback or [0]

    def estimate_attack_max_damage(self, player_id: int, attack_index: int) -> int:
        _min_damage, max_damage = self.estimate_attack_range(player_id, attack_index)
        return max(0, int(max_damage))

    def estimate_attack_range(self, player_id: int, attack_index: int) -> tuple[int, int]:
        selection = self.preview_attack_selection(player_id, attack_index)
        if selection.is_reload_action:
            return 0, 0

        attack_for_estimate = dict(selection.attack)
        damage_buff = 0
        attacker_hp = self._hp_for(player_id)
        attacker_max_hp = self._max_hp_for(player_id)
        defender_hp = self._hp_for(selection.defender_id)
        defender_max_hp = self._max_hp_for(selection.defender_id)

        conditional_self_pct = bot_module._maybe_float(selection.attack.get("bonus_if_self_hp_below_pct"))
        conditional_self_bonus = bot_module._maybe_int(selection.attack.get("bonus_damage_if_condition", 0)) or 0
        if conditional_self_pct is not None and attacker_hp <= int(attacker_max_hp * conditional_self_pct):
            damage_buff += conditional_self_bonus

        conditional_enemy_pct = bot_module._maybe_float(selection.attack.get("conditional_enemy_hp_below_pct"))
        if conditional_enemy_pct is not None and defender_hp <= int(defender_max_hp * conditional_enemy_pct):
            attack_for_estimate["damage"] = bot_module._coerce_damage_input(selection.attack.get("damage_if_condition"), default=0)
        else:
            attack_for_estimate["damage"] = selection.base_damage

        if selection.attack.get("add_absorbed_damage"):
            damage_buff += int(self.absorbed_damage.get(player_id, 0) or 0)

        min_damage, max_damage = bot_module._attack_total_damage_range(
            attack_for_estimate,
            max_only_bonus=0,
            flat_bonus=damage_buff,
        )
        if max_damage > 0 and self.pending_flat_bonus_uses.get(player_id, 0) > 0:
            flat_bonus = int(self.pending_flat_bonus.get(player_id, 0) or 0)
            min_damage += flat_bonus
            max_damage += flat_bonus
        if max_damage > 0:
            restricted_bonus, _restricted_effect = bot_module._matching_restricted_flat_damage_bonus(
                self.active_effects,
                player_id,
                selection.attack,
                attack_index=selection.attack_index,
                standard_index=selection.standard_index,
            )
            min_damage += restricted_bonus
            max_damage += restricted_bonus
        if max_damage > 0 and self.pending_multiplier_uses.get(player_id, 0) > 0:
            multiplier = float(self.pending_multiplier.get(player_id, 1.0) or 1.0)
            min_damage = int(round(min_damage * multiplier))
            max_damage = int(round(max_damage * multiplier))
        if bot_module._force_min_damage_active(self.active_effects, player_id):
            max_damage = max(0, int(min_damage))
        return max(0, int(min_damage)), max(0, int(max_damage))

    def skip_stunned_turn_if_needed(self) -> CombatStepResult | None:
        actor_id = self.current_turn
        if not self.stunned_next_turn.get(actor_id, False):
            return None
        self.stunned_next_turn[actor_id] = False
        airborne_owner_id = self.other_player(actor_id)
        if self.airborne_pending_landing.get(airborne_owner_id):
            self._consume_airborne_evade_marker(airborne_owner_id)
        bot_module._consume_turn_end_decay_effects(self.active_effects, actor_id)
        self.current_turn = airborne_owner_id
        self.reduce_cooldowns(self.current_turn)
        return CombatStepResult(
            actor_id=actor_id,
            defender_id=airborne_owner_id,
            attack_index=None,
            attack_name="Zug ausgelassen",
            damage=0,
            attacker_hp=self._hp_for(actor_id),
            defender_hp=self._hp_for(airborne_owner_id),
            skipped=True,
        )

    def is_finished(self) -> bool:
        return self._hp_for(self.player1_id) <= 0 or self._hp_for(self.player2_id) <= 0

    def is_draw(self) -> bool:
        return self._hp_for(self.player1_id) <= 0 and self._hp_for(self.player2_id) <= 0

    def winner_id(self) -> int | None:
        if self.is_draw():
            # Wie im echten Kampf: Fallen beide im selben Zug, gewinnt der Angreifer.
            return self._last_actor_id
        if self._hp_for(self.player1_id) <= 0:
            return self.player2_id
        if self._hp_for(self.player2_id) <= 0:
            return self.player1_id
        return None

    def perform_turn(self, attack_index: int) -> CombatStepResult:
        if self.is_finished():
            winner_id = self.winner_id()
            loser_id = self.other_player(winner_id) if winner_id is not None else None
            return CombatStepResult(
                actor_id=self.current_turn,
                defender_id=self.other_player(self.current_turn),
                attack_index=None,
                attack_name="Kampf beendet",
                damage=0,
                attacker_hp=self._hp_for(self.current_turn),
                defender_hp=self._hp_for(self.other_player(self.current_turn)),
                winner_id=winner_id,
                loser_id=loser_id,
            )

        skipped = self.skip_stunned_turn_if_needed()
        if skipped is not None:
            return skipped

        actor_id = self.current_turn
        defender_id = self.other_player(actor_id)
        effect_events: list[str] = []
        legal = self.legal_attack_indices(actor_id)
        if attack_index not in legal:
            raise ValueError(f"Illegal attack index {attack_index} for player {actor_id}; legal={legal}")

        selection = self.preview_attack_selection(actor_id, attack_index)
        attack = selection.attack
        attack_name = str(selection.attack_name)
        is_reload_action = selection.is_reload_action
        is_forced_landing = selection.is_forced_landing
        if is_forced_landing:
            self.resolve_forced_landing_if_due(actor_id, effect_events)

        # Ab hier rechnet derselbe Code wie im echten Kampf (BattleMechanicsMixin in bot.py).
        self._regen_tick_with_event(actor_id, effect_events)
        _pre_burn_total, dot_tick_events = bot_module._apply_dot_ticks_for_applier(
            self.active_effects,
            target_id=defender_id,
            applier_id=actor_id,
            damage_callback=(lambda amount: self._apply_non_heal_damage(defender_id, amount)),
        )
        effect_events.extend(dot_tick_events)
        outcome = self._resolve_attack_hit(
            effect_events,
            actor_id=actor_id,
            defender_id=defender_id,
            attack=attack,
            attack_index=attack_index,
            standard_index=selection.standard_index,
            attack_name=attack_name,
            context="headless_player_attack",
            is_reload_action=is_reload_action,
            is_forced_landing=is_forced_landing,
        )
        self.round_counter += 1
        self._last_actor_id = actor_id
        burning_duration: int | None = None
        if not is_reload_action:
            self.activate_delayed_defense_after_attack(
                actor_id,
                effect_events,
                attack_landed=bool(outcome.hits and outcome.damage > 0),
            )
            _confusion_applied, burning_duration = self._apply_attack_effects(
                effect_events,
                actor_id=actor_id,
                defender_id=defender_id,
                attack=attack,
                attack_index=attack_index,
                attack_name=attack_name,
                outcome=outcome,
                is_forced_landing=is_forced_landing,
            )
        bot_module._record_last_special_attack(
            self.last_special_attack,
            actor_id=actor_id,
            attack_index=attack_index,
            attacks=self.attacks_for(actor_id),
            attack=attack,
            card_name=self._card_name_for(actor_id),
            attack_name=attack_name,
            is_reload_action=is_reload_action,
            is_forced_landing=is_forced_landing,
        )
        self._finish_action(
            effect_events,
            actor_id=actor_id,
            attack=attack,
            attack_index=attack_index,
            outcome=outcome,
            is_reload_action=is_reload_action,
            is_forced_landing=is_forced_landing,
            burning_duration=burning_duration,
        )
        if self.airborne_pending_landing.get(defender_id):
            self._consume_airborne_evade_marker(defender_id)

        winner_id = self.winner_id()
        loser_id = self.other_player(winner_id) if winner_id is not None else None
        if not self.is_finished():
            bot_module._consume_turn_end_decay_effects(self.active_effects, actor_id)
            self.current_turn = defender_id
            self.reduce_cooldowns(self.current_turn)

        return CombatStepResult(
            actor_id=actor_id,
            defender_id=defender_id,
            attack_index=attack_index,
            attack_name=attack_name,
            damage=max(0, int(outcome.damage or 0)),
            attacker_hp=self._hp_for(actor_id),
            defender_hp=self._hp_for(defender_id),
            winner_id=winner_id,
            loser_id=loser_id,
            events=effect_events if self.debug else [],
        )
