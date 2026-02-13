"""玩家状态管理。

管理血量、护盾及持续性状态效果（灼烧、中毒、再生）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

DEFAULT_HEALTH = 800

# 状态效果的 tick 间隔（毫秒）
EFFECT_TICK_INTERVAL_MS = 1000   # 中毒/再生
BURN_TICK_INTERVAL_MS = 500      # 灼烧单独 0.5s
BURN_DECAY_RATE = 0.95           # 灼烧每次 tick 衰减 5%


@dataclass
class StatusEffect:
    """持续性状态效果。"""
    amount: float           # 每次 tick 的效果量
    remaining_ticks: int    # 剩余 tick 次数
    source_name: str = ""   # 来源物品名（用于日志）


class PlayerState:
    """玩家战斗状态。"""

    def __init__(self, name: str = "Player", health: int = DEFAULT_HEALTH):
        self.name = name
        self.health_max = health
        self.health = health
        self.shield = 0

        # 持续效果
        self.burn_amount: int = 0      # 灼烧：单一累计值
        self.poison_stacks: list[StatusEffect] = []
        self.regen_stacks: list[StatusEffect] = []

        # 效果 tick 计时器
        self._effect_timer_ms = 0      # 中毒/再生
        self._burn_timer_ms = 0        # 灼烧独立计时

        # 战斗日志
        self.log: list[str] = []

    @property
    def is_dead(self) -> bool:
        return self.health <= 0

    @property
    def effective_hp(self) -> int:
        """血量 + 护盾。"""
        return self.health + self.shield

    def take_damage(self, amount: float, source: str = "") -> int:
        """受到伤害。先扣护盾，再扣血。返回实际伤害。"""
        amount = int(max(0, amount))
        if amount == 0:
            return 0

        actual = amount
        # 先扣护盾
        if self.shield > 0:
            shield_absorbed = min(self.shield, amount)
            self.shield -= shield_absorbed
            amount -= shield_absorbed

        # 再扣血
        if amount > 0:
            self.health = max(0, self.health - amount)

        self._log(f"受到 {actual} 伤害 (来自 {source})，血量 {self.health}/{self.health_max}，护盾 {self.shield}")
        return actual

    def take_burn_damage(self, amount: float, source: str = "") -> int:
        """灼烧伤害。护盾减免 50%。"""
        amount = int(max(0, amount))
        if amount == 0:
            return 0

        # 护盾减免 50% 灼烧伤害
        if self.shield > 0:
            shield_block = int(amount * 0.5)
            shield_absorbed = min(self.shield, shield_block)
            self.shield -= shield_absorbed
            amount -= shield_absorbed

        if amount > 0:
            self.health = max(0, self.health - amount)

        return amount

    def take_poison_damage(self, amount: float, source: str = "") -> int:
        """中毒伤害。无视护盾。"""
        amount = int(max(0, amount))
        if amount > 0:
            self.health = max(0, self.health - amount)
        return amount

    def apply_shield(self, amount: float, source: str = "") -> None:
        """施加护盾。"""
        amount = int(max(0, amount))
        self.shield += amount
        self._log(f"获得 {amount} 护盾 (来自 {source})，总护盾 {self.shield}")

    def heal(self, amount: float, source: str = "") -> int:
        """治疗。不超过最大血量。返回实际治疗量。"""
        amount = int(max(0, amount))
        old_health = self.health
        self.health = min(self.health_max, self.health + amount)
        actual = self.health - old_health
        if actual > 0:
            self._log(f"恢复 {actual} 生命 (来自 {source})，血量 {self.health}/{self.health_max}")
        return actual

    def apply_burn(self, amount: float, source: str = "") -> None:
        """施加灼烧效果。累加到单一灼烧值，每 0.5s tick 衰减 5%（最低1）。"""
        amount = int(max(0, amount))
        if amount <= 0:
            return
        self.burn_amount += amount
        self._log(f"被施加 {amount} 灼烧 (来自 {source})，总灼烧 {self.burn_amount}")

    def apply_poison(self, amount: float, source: str = "") -> None:
        """施加中毒效果。中毒恒定伤害。"""
        amount = max(0, amount)
        if amount <= 0:
            return
        # 中毒持续 tick 数 = amount（每 tick 伤害 1）
        ticks = int(amount)
        self.poison_stacks.append(StatusEffect(amount=1, remaining_ticks=ticks, source_name=source))
        self._log(f"被施加 {amount} 中毒 (来自 {source})")

    def apply_regen(self, amount: float, source: str = "") -> None:
        """施加再生效果。"""
        amount = max(0, amount)
        if amount <= 0:
            return
        ticks = int(amount)
        self.regen_stacks.append(StatusEffect(amount=1, remaining_ticks=ticks, source_name=source))
        self._log(f"被施加 {amount} 再生 (来自 {source})")

    def tick_effects(self, dt_ms: int) -> list[str]:
        """推进持续效果。灼烧 0.5s tick，中毒/再生 1s tick。

        返回本次 tick 的事件描述列表（用于战斗日志）。
        """
        events: list[str] = []

        # ── 灼烧 tick (每 500ms) ──
        self._burn_timer_ms += dt_ms
        if self._burn_timer_ms >= BURN_TICK_INTERVAL_MS:
            self._burn_timer_ms -= BURN_TICK_INTERVAL_MS
            if self.burn_amount >= 1:
                old_amount = self.burn_amount
                dmg = self.take_burn_damage(self.burn_amount, "灼烧")
                # 衰减 5%，最低衰减 1，数值始终为整数
                decay = max(1, int(self.burn_amount * (1 - BURN_DECAY_RATE)))
                self.burn_amount = self.burn_amount - decay
                events.append(
                    f"灼烧 -{dmg} (层数 {old_amount}→{self.burn_amount}) "
                    f"| HP={self.health}/{self.health_max} 护盾={self.shield}"
                )

        # ── 中毒 / 再生 tick (每 1000ms) ──
        self._effect_timer_ms += dt_ms
        if self._effect_timer_ms < EFFECT_TICK_INTERVAL_MS:
            return events
        self._effect_timer_ms -= EFFECT_TICK_INTERVAL_MS

        # 中毒 tick
        new_poison = []
        for effect in self.poison_stacks:
            dmg = self.take_poison_damage(effect.amount, f"中毒({effect.source_name})")
            effect.remaining_ticks -= 1
            events.append(
                f"中毒({effect.source_name}) -{dmg} (剩余{effect.remaining_ticks}tick) "
                f"| HP={self.health}/{self.health_max}"
            )
            if effect.remaining_ticks > 0:
                new_poison.append(effect)
        self.poison_stacks = new_poison

        # 再生 tick
        new_regen = []
        for effect in self.regen_stacks:
            actual = self.heal(effect.amount, f"再生({effect.source_name})")
            effect.remaining_ticks -= 1
            if actual > 0:
                events.append(
                    f"再生({effect.source_name}) +{actual} (剩余{effect.remaining_ticks}tick) "
                    f"| HP={self.health}/{self.health_max}"
                )
            if effect.remaining_ticks > 0:
                new_regen.append(effect)
        self.regen_stacks = new_regen

        return events

    def _log(self, msg: str) -> None:
        self.log.append(f"[{self.name}] {msg}")

    def __repr__(self) -> str:
        return f"Player({self.name}, HP={self.health}/{self.health_max}, Shield={self.shield})"
