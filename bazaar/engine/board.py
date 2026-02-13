"""棋盘与物品运行时状态。

BoardItem 包装 Card，维护冷却、弹药等战斗中的运行时状态。
Board 管理物品的位置布局。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..models import Ability, Aura, Card


class BoardItem:
    """棋盘上的一个物品实例（运行时状态）。"""

    def __init__(self, card: Card, tier: str | None = None, position: int = 0, enchantment: str | None = None):
        self.card = card
        self.tier = tier or card.base_tier
        self.position = position
        self.enchantment = enchantment

        # 从 Card 数据初始化运行时属性
        self._base_attrs = card.get_attributes(self.tier)

        # 附魔属性覆盖
        if enchantment and enchantment in card.enchantments:
            ench = card.enchantments[enchantment]
            for k, v in ench.attributes.items():
                if k not in self._base_attrs:
                    self._base_attrs[k] = v
                else:
                    self._base_attrs[k] = self._base_attrs[k] + v

        # 战斗中的临时修改 [{attr, value, duration}]
        self._temp_modifiers: list[dict] = []

        # 动态光环修改器 [{attr, value_spec, op, context}]
        # 每次读取属性时根据 value_spec 重新计算（支持引用值如 HealAmount×10%）
        self._aura_modifiers: list[dict] = []
        self._resolving_auras: set[str] = set()  # 递归防护

        # 冷却系统
        cd = self._base_attrs.get("CooldownMax", 0)
        self.cooldown_max = float(cd)
        self.cooldown_remaining = float(cd)  # 开局满冷却

        # 弹药系统
        ammo_max = self._base_attrs.get("AmmoMax")
        self.ammo_max = int(ammo_max) if ammo_max is not None else None
        self.ammo = self.ammo_max

        # 状态标记
        self.is_flying = False
        self.is_disabled = False
        self.freeze_remaining_ms: float = 0  # 冻结剩余时间

        # 被动触发内置冷却 (250ms)
        self.last_trigger_ms: float = -250  # 初始可立即触发

    @property
    def name(self) -> str:
        return self.card.name

    @property
    def display_name(self) -> str:
        """中文显示名 (有中文名时用中文，否则英文)。"""
        return self.card.name_zh or self.card.name

    @property
    def has_cooldown(self) -> bool:
        return self.cooldown_max > 0

    def get_attribute(self, name: str, default: float = 0) -> float:
        """获取属性最终值（基础 + 临时修改 + 动态光环）。"""
        base = float(self._base_attrs.get(name, default))

        # 应用静态临时修改
        add_total = 0.0
        mul_total = 1.0
        for mod in self._temp_modifiers:
            if mod["attr"] == name:
                if mod["op"] == "Add":
                    add_total += mod["value"]
                elif mod["op"] == "Multiply":
                    mul_total *= mod["value"]
                elif mod["op"] == "Subtract":
                    add_total -= mod["value"]

        # 应用动态光环修改器（每次重新计算）
        if self._aura_modifiers and name not in self._resolving_auras:
            self._resolving_auras.add(name)
            try:
                from .values import resolve_value
                for amod in self._aura_modifiers:
                    if amod["attr"] == name:
                        val = resolve_value(amod["value_spec"], amod["context"])
                        if amod["op"] == "Add":
                            add_total += val
                        elif amod["op"] == "Multiply":
                            mul_total *= val
                        elif amod["op"] == "Subtract":
                            add_total -= val
            finally:
                self._resolving_auras.discard(name)

        return (base + add_total) * mul_total

    def set_base_attribute(self, name: str, value: float) -> None:
        """直接设置基础属性（永久修改）。"""
        self._base_attrs[name] = value

    def add_temp_modifier(self, attr: str, value: float, op: str = "Add", duration: str = "UntilEndOfCombat") -> None:
        """添加临时属性修改。"""
        self._temp_modifiers.append({"attr": attr, "value": value, "op": op, "duration": duration})

    def add_aura_modifier(self, attr: str, value_spec: dict, op: str, context: Any) -> None:
        """添加动态光环修改器（每次读取属性时根据 value_spec 重新计算）。"""
        self._aura_modifiers.append({"attr": attr, "value_spec": value_spec, "op": op, "context": context})

    def clear_temp_modifiers(self) -> None:
        """清除所有临时修改（战斗结束）。"""
        self._temp_modifiers.clear()

    def get_active_abilities(self) -> list[Ability]:
        """获取当前品阶和附魔下的生效能力。"""
        abilities: list[Ability] = []

        # 品阶能力
        tier_data = self.card.tiers.get(self.tier)
        if tier_data:
            for aid in tier_data.ability_ids:
                if aid in self.card.abilities:
                    abilities.append(self.card.abilities[aid])
        elif self.card.abilities:
            # 没有品阶数据时，使用所有能力
            abilities.extend(self.card.abilities.values())

        # 附魔能力
        if self.enchantment and self.enchantment in self.card.enchantments:
            ench = self.card.enchantments[self.enchantment]
            abilities.extend(ench.abilities.values())

        return abilities

    def get_active_auras(self) -> list[Aura]:
        """获取当前品阶和附魔下的生效光环。"""
        auras: list[Aura] = []

        tier_data = self.card.tiers.get(self.tier)
        if tier_data:
            for auid in tier_data.aura_ids:
                if auid in self.card.auras:
                    auras.append(self.card.auras[auid])
        elif self.card.auras:
            auras.extend(self.card.auras.values())

        # 附魔光环
        if self.enchantment and self.enchantment in self.card.enchantments:
            ench = self.card.enchantments[self.enchantment]
            auras.extend(ench.auras.values())

        return auras

    def advance_cooldown(self, dt_ms: float) -> bool:
        """推进冷却。返回是否就绪（可触发）。"""
        if not self.has_cooldown or self.is_disabled:
            return False

        # 冻结期间不推进
        if self.freeze_remaining_ms > 0:
            self.freeze_remaining_ms = max(0, self.freeze_remaining_ms - dt_ms)
            return False

        self.cooldown_remaining = max(0, self.cooldown_remaining - dt_ms)
        return self.cooldown_remaining <= 0

    def reset_cooldown(self) -> None:
        """重置冷却（触发后）。"""
        self.cooldown_remaining = self.get_attribute("CooldownMax", self.cooldown_max)

    def charge(self, amount_ms: float) -> None:
        """充能：立即推进冷却。"""
        self.cooldown_remaining = max(0, self.cooldown_remaining - amount_ms)

    def freeze(self, duration_ms: float) -> None:
        """冻结。"""
        self.freeze_remaining_ms += duration_ms

    def reload(self, amount: int = 1) -> None:
        """装填弹药。不超过最大弹药数。若因弹药耗尽被禁用则重新启用。"""
        if self.ammo_max is None:
            return
        old_ammo = self.ammo or 0
        self.ammo = min(self.ammo_max, old_ammo + amount)
        if self.ammo > 0 and self.is_disabled and old_ammo <= 0:
            self.is_disabled = False

    def has_tag(self, tag: str) -> bool:
        """检查是否有指定标签（含显示标签和全部标签）。"""
        return tag in self.card.tags or tag in self.card.display_tags

    def __repr__(self) -> str:
        cd_str = f" cd={self.cooldown_remaining:.0f}/{self.cooldown_max:.0f}ms" if self.has_cooldown else ""
        return f"BoardItem({self.name}, pos={self.position}{cd_str})"


class Board:
    """玩家棋盘，管理物品位置布局。"""

    MAX_SLOTS = 10

    def __init__(self, items: list[BoardItem] | None = None):
        self.items: list[BoardItem] = items or []
        # 确保位置正确
        for i, item in enumerate(self.items):
            item.position = i

    def active_items(self) -> list[BoardItem]:
        """获取所有非飞行中的活跃物品。"""
        return [item for item in self.items if not item.is_flying]

    def all_items(self) -> list[BoardItem]:
        """获取所有物品（含飞行中）。"""
        return list(self.items)

    def neighbors(self, position: int) -> list[BoardItem]:
        """获取相邻物品（左右各一）。"""
        result = []
        for item in self.items:
            if item.position == position - 1 or item.position == position + 1:
                result.append(item)
        return result

    def left_of(self, position: int) -> list[BoardItem]:
        """位置左边的物品。"""
        return [item for item in self.items if item.position == position - 1]

    def right_of(self, position: int) -> list[BoardItem]:
        """位置右边的物品。"""
        return [item for item in self.items if item.position == position + 1]

    def all_left(self, position: int) -> list[BoardItem]:
        """位置左边的所有物品。"""
        return [item for item in self.items if item.position < position]

    def all_right(self, position: int) -> list[BoardItem]:
        """位置右边的所有物品。"""
        return [item for item in self.items if item.position > position]

    def leftmost(self) -> BoardItem | None:
        """最左边的物品。"""
        return self.items[0] if self.items else None

    def rightmost(self) -> BoardItem | None:
        """最右边的物品。"""
        return self.items[-1] if self.items else None

    def items_with_tag(self, tag: str) -> list[BoardItem]:
        """按标签筛选。"""
        return [item for item in self.items if item.has_tag(tag)]

    def __len__(self) -> int:
        return len(self.items)

    def __repr__(self) -> str:
        return f"Board({len(self.items)} items)"
