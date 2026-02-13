"""The Bazaar 数据模型。

定义物品(Item)、技能(Skill)及其子结构的数据模型，
用于战斗模拟器的数值计算。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ── 枚举 ──────────────────────────────────────────────────────────────

class CardType(str, Enum):
    ITEM = "Item"
    SKILL = "Skill"
    COMBAT_ENCOUNTER = "CombatEncounter"
    EVENT_ENCOUNTER = "EventEncounter"
    MERCHANT = "Merchant"
    TRAINER = "Trainer"
    MONSTER = "Monster"


class Tier(str, Enum):
    BRONZE = "Bronze"
    SILVER = "Silver"
    GOLD = "Gold"
    DIAMOND = "Diamond"
    LEGENDARY = "Legendary"


class Size(str, Enum):
    SMALL = "Small"
    MEDIUM = "Medium"
    LARGE = "Large"


class Priority(str, Enum):
    HIGH = "High"
    NORMAL = "Normal"
    LOW = "Low"


class ActiveIn(str, Enum):
    HAND_ONLY = "HandOnly"
    HAND_AND_STASH = "HandAndStash"


# ── 能力 & 光环 ────────────────────────────────────────────────────────

@dataclass
class Ability:
    """物品/技能的主动/被动能力。"""
    id: str
    trigger: dict[str, Any]       # {$type: "TTriggerOnItemUsed", Subject: {...}, ...}
    action: dict[str, Any]        # {$type: "TActionPlayerDamage", Target: {...}, ...}
    active_in: str = "HandOnly"
    priority: str = "Normal"
    works_in: str = "Anywhere"
    prerequisites: dict | None = None

    @classmethod
    def from_raw(cls, raw: dict) -> Ability:
        return cls(
            id=raw.get("Id", ""),
            trigger=raw.get("Trigger", {}),
            action=raw.get("Action", {}),
            active_in=raw.get("ActiveIn", "HandOnly"),
            priority=raw.get("Priority", "Normal"),
            works_in=raw.get("WorksIn", "Anywhere"),
            prerequisites=raw.get("Prerequisites"),
        )


@dataclass
class Aura:
    """持续生效的光环效果。"""
    id: str
    action: dict[str, Any]
    active_in: str = "HandAndStash"
    prerequisites: dict | None = None

    @classmethod
    def from_raw(cls, raw: dict) -> Aura:
        return cls(
            id=raw.get("Id", ""),
            action=raw.get("Action", {}),
            active_in=raw.get("ActiveIn", "HandAndStash"),
            prerequisites=raw.get("Prerequisites"),
        )


# ── 附魔 ──────────────────────────────────────────────────────────────

@dataclass
class Enchantment:
    """物品附魔，可修改属性并添加额外能力/光环。"""
    name: str
    attributes: dict[str, int | float] = field(default_factory=dict)
    abilities: dict[str, Ability] = field(default_factory=dict)
    auras: dict[str, Aura] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    hidden_tags: list[str] = field(default_factory=list)
    tooltips: list[str] = field(default_factory=list)

    @classmethod
    def from_raw(cls, name: str, raw: dict) -> Enchantment:
        abilities = {}
        for aid, adata in raw.get("Abilities", {}).items():
            abilities[aid] = Ability.from_raw(adata)
        auras = {}
        for auid, audata in raw.get("Auras", {}).items():
            auras[auid] = Aura.from_raw(audata)
        return cls(
            name=name,
            attributes=raw.get("Attributes", {}),
            abilities=abilities,
            auras=auras,
            tags=raw.get("Tags", []),
            hidden_tags=raw.get("HiddenTags", []),
            tooltips=raw.get("ReplacedTooltips", []),
        )


# ── 品阶数据 ──────────────────────────────────────────────────────────

@dataclass
class TierData:
    """某个品阶下的能力引用和属性覆盖。"""
    ability_ids: list[str] = field(default_factory=list)
    aura_ids: list[str] = field(default_factory=list)
    override_attributes: dict[str, int | float] = field(default_factory=dict)
    active_tooltips: list[int] = field(default_factory=list)

    @classmethod
    def from_raw(cls, raw: dict) -> TierData:
        return cls(
            ability_ids=raw.get("AbilityIds", []),
            aura_ids=raw.get("AuraIds", []),
            override_attributes=raw.get("OverrideAttributes", {}),
            active_tooltips=raw.get("ActiveTooltips", []),
        )


# ── 卡牌 ─────────────────────────────────────────────────────────────

@dataclass
class Card:
    """The Bazaar 中的一张卡牌（物品或技能）。"""
    id: str
    type: str
    name: str
    name_zh: str = ""
    size: str | None = None
    base_tier: str = "Bronze"
    heroes: list[str] = field(default_factory=list)
    display_tags: list[str] = field(default_factory=list)
    hidden_tags: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    # 数值属性
    base_attributes: dict[str, int | float] = field(default_factory=dict)
    tiers: dict[str, TierData] = field(default_factory=dict)
    tooltip_replacements: dict[str, dict[str, int | float]] = field(default_factory=dict)

    # 能力与光环（完整数据，从 getCard 获取）
    abilities: dict[str, Ability] = field(default_factory=dict)
    auras: dict[str, Aura] = field(default_factory=dict)

    # 附魔
    enchantments: dict[str, Enchantment] = field(default_factory=dict)

    # 描述文本
    tooltips: list[dict[str, Any]] = field(default_factory=list)

    # 原始数据（保留以备需要）
    _raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_raw(cls, raw: dict) -> Card:
        """从 API 原始 JSON 构建 Card 对象。"""
        # 品阶
        tiers = {}
        for tier_name, tier_data in (raw.get("Tiers") or {}).items():
            tiers[tier_name] = TierData.from_raw(tier_data)

        # 能力
        abilities = {}
        for aid, adata in (raw.get("Abilities") or {}).items():
            abilities[aid] = Ability.from_raw(adata)

        # 光环
        auras = {}
        for auid, audata in (raw.get("Auras") or {}).items():
            auras[auid] = Aura.from_raw(audata)

        # 附魔
        enchantments = {}
        for ename, edata in (raw.get("Enchantments") or {}).items():
            enchantments[ename] = Enchantment.from_raw(ename, edata)

        title = raw.get("Title", {})
        name = title.get("Text", "") if isinstance(title, dict) else str(title)

        # 提取中文名（修复 UTF-8 双重编码）
        name_zh = ""
        zh_data = raw.get("Translations", {}).get("zh-CN", {})
        if zh_data:
            zh_title = zh_data.get("Title", {})
            zh_raw = zh_title.get("Text", "") if isinstance(zh_title, dict) else ""
            if zh_raw:
                try:
                    name_zh = zh_raw.encode("latin-1").decode("utf-8")
                except (UnicodeDecodeError, UnicodeEncodeError):
                    name_zh = zh_raw

        return cls(
            id=raw.get("Id", ""),
            type=raw.get("Type", ""),
            name=name,
            name_zh=name_zh,
            size=raw.get("Size"),
            base_tier=raw.get("BaseTier", "Bronze"),
            heroes=raw.get("Heroes", []),
            display_tags=raw.get("DisplayTags", []),
            hidden_tags=raw.get("HiddenTags", []),
            tags=raw.get("Tags", []),
            base_attributes=raw.get("BaseAttributes", {}),
            tiers=tiers,
            tooltip_replacements=raw.get("TooltipReplacements", {}),
            abilities=abilities,
            auras=auras,
            enchantments=enchantments,
            tooltips=raw.get("Tooltips", []),
            _raw=raw,
        )

    def get_attributes(self, tier: str) -> dict[str, int | float]:
        """获取指定品阶下的最终属性值（基础 + 覆盖）。"""
        attrs = dict(self.base_attributes)
        if tier in self.tiers:
            attrs.update(self.tiers[tier].override_attributes)
        return attrs

    @property
    def cooldown_ms(self) -> int:
        """基础冷却时间（毫秒）。"""
        return int(self.base_attributes.get("CooldownMax", 0))

    @property
    def slot_size(self) -> int:
        """占用格位数。"""
        return {"Small": 1, "Medium": 2, "Large": 3}.get(self.size or "", 0)

    def __repr__(self) -> str:
        return f"Card({self.name!r}, type={self.type}, tier={self.base_tier}, size={self.size})"
