"""值解析器。

解析 TFixedValue、TReferenceValueCardAttribute、TReferenceValuePlayerAttribute
等值类型，将 JSON 描述转为具体数值。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .board import BoardItem
    from .player import PlayerState


def resolve_value(spec: dict[str, Any], context: ActionContext) -> float:
    """解析值规格，返回具体数值。"""
    if spec is None:
        return 0.0

    vtype = spec.get("$type", "")

    if vtype == "TFixedValue":
        return float(spec.get("Value", 0))

    if vtype == "TReferenceValueCardAttribute":
        return _resolve_card_attribute(spec, context)

    if vtype == "TReferenceValuePlayerAttribute":
        return _resolve_player_attribute(spec, context)

    if vtype == "TReferenceValueCardCount":
        return _resolve_card_count(spec, context)

    if vtype == "TReferenceValueCardTagCount":
        return _resolve_card_tag_count(spec, context)

    if vtype == "TReferenceValueCardAttributeAggregate":
        return _resolve_card_attribute_aggregate(spec, context)

    if vtype == "TReferenceValuePlayerAttributeChange":
        return _resolve_player_attribute_change(spec, context)

    return 0.0


def _resolve_card_attribute(spec: dict, context: ActionContext) -> float:
    """TReferenceValueCardAttribute: 读取卡牌属性值。"""
    from .targets import resolve_card_targets

    target_spec = spec.get("Target")
    attr_type = spec.get("AttributeType", "")
    default = float(spec.get("DefaultValue", 0))

    targets = resolve_card_targets(target_spec, context) if target_spec else [context.source_item]
    if not targets:
        base = default
    else:
        base = targets[0].get_attribute(attr_type, default)

    return _apply_modifier(base, spec.get("Modifier"))


def _resolve_player_attribute(spec: dict, context: ActionContext) -> float:
    """TReferenceValuePlayerAttribute: 读取玩家属性值。"""
    from .targets import resolve_player_targets

    target_spec = spec.get("Target")
    attr_type = spec.get("AttributeType", "")
    default = float(spec.get("DefaultValue", 0))

    targets = resolve_player_targets(target_spec, context) if target_spec else [context.owner]
    if not targets:
        base = default
    else:
        player = targets[0]
        if attr_type == "Health":
            base = float(player.health)
        elif attr_type == "HealthMax":
            base = float(player.health_max)
        elif attr_type == "Shield":
            base = float(player.shield)
        else:
            base = default

    return _apply_modifier(base, spec.get("Modifier"))


def _resolve_card_count(spec: dict, context: ActionContext) -> float:
    """TReferenceValueCardCount: 统计符合条件的卡牌数量。"""
    from .targets import resolve_card_targets

    target_spec = spec.get("Target")
    default = float(spec.get("DefaultValue", 0))

    if not target_spec:
        return default

    targets = resolve_card_targets(target_spec, context)
    count = float(len(targets))
    return _apply_modifier(count, spec.get("Modifier"))


def _resolve_card_tag_count(spec: dict, context: ActionContext) -> float:
    """TReferenceValueCardTagCount: 统计卡牌标签数量。"""
    default = float(spec.get("DefaultValue", 0))
    # 简化实现
    return _apply_modifier(default, spec.get("Modifier"))


def _resolve_card_attribute_aggregate(spec: dict, context: ActionContext) -> float:
    """TReferenceValueCardAttributeAggregate: 聚合多张卡牌的属性值。"""
    from .targets import resolve_card_targets

    target_spec = spec.get("Target")
    attr_type = spec.get("AttributeType", "")
    default = float(spec.get("DefaultValue", 0))

    if not target_spec:
        return default

    targets = resolve_card_targets(target_spec, context)
    total = sum(t.get_attribute(attr_type, 0) for t in targets)
    return _apply_modifier(float(total), spec.get("Modifier"))


def _resolve_player_attribute_change(spec: dict, context: ActionContext) -> float:
    """TReferenceValuePlayerAttributeChange: 读取触发事件中的属性变化量。

    用于 OnPlayerAttributeChanged 触发时获取属性变动的增量。
    """
    default = float(spec.get("DefaultValue", 0))
    base = context.attribute_change_amount if context.attribute_change_amount != 0 else default
    return _apply_modifier(base, spec.get("Modifier"))


def _apply_modifier(base: float, modifier: dict | None) -> float:
    """应用 Modifier（乘法/加法）。"""
    if modifier is None:
        return base

    mode = modifier.get("ModifyMode", "Multiply")
    value_spec = modifier.get("Value", {})
    mod_value = float(value_spec.get("Value", 1)) if isinstance(value_spec, dict) else float(value_spec)
    should_round = modifier.get("ShouldRound", False)

    if mode == "Multiply":
        result = base * mod_value
    elif mode == "Add":
        result = base + mod_value
    elif mode == "Subtract":
        result = base - mod_value
    else:
        result = base

    if should_round:
        result = round(result)

    return result


class ActionContext:
    """动作执行上下文，在触发链中传递状态。"""

    __slots__ = (
        "source_item", "owner", "opponent",
        "owner_board", "opponent_board",
        "trigger_source", "crit_multiplier",
        "cascade_depth", "engine",
        "attribute_change_amount",
    )

    def __init__(
        self,
        source_item: BoardItem,
        owner: PlayerState,
        opponent: PlayerState,
        owner_board: Any = None,
        opponent_board: Any = None,
        trigger_source: BoardItem | None = None,
        crit_multiplier: float = 1.0,
        cascade_depth: int = 0,
        engine: Any = None,
        attribute_change_amount: float = 0.0,
    ):
        self.source_item = source_item
        self.owner = owner
        self.opponent = opponent
        self.owner_board = owner_board
        self.opponent_board = opponent_board
        self.trigger_source = trigger_source or source_item
        self.crit_multiplier = crit_multiplier
        self.cascade_depth = cascade_depth
        self.engine = engine
        self.attribute_change_amount = attribute_change_amount

    def with_source(self, new_source: BoardItem) -> ActionContext:
        """创建新上下文，替换 source_item。"""
        return ActionContext(
            source_item=new_source,
            owner=self.owner,
            opponent=self.opponent,
            owner_board=self.owner_board,
            opponent_board=self.opponent_board,
            trigger_source=self.trigger_source,
            crit_multiplier=self.crit_multiplier,
            cascade_depth=self.cascade_depth,
            engine=self.engine,
        )

    def deeper(self) -> ActionContext:
        """创建级联深度+1的新上下文。"""
        return ActionContext(
            source_item=self.source_item,
            owner=self.owner,
            opponent=self.opponent,
            owner_board=self.owner_board,
            opponent_board=self.opponent_board,
            trigger_source=self.trigger_source,
            crit_multiplier=self.crit_multiplier,
            cascade_depth=self.cascade_depth + 1,
            engine=self.engine,
        )
