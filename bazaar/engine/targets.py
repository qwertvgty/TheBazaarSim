"""目标解析器。

解析 TTargetCardSelf、TTargetPlayerRelative、TTargetCardRandom 等目标类型，
返回具体的 BoardItem 或 PlayerState 列表。
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any

from . import conditions as cond

if TYPE_CHECKING:
    from .board import Board, BoardItem
    from .player import PlayerState
    from .values import ActionContext


def resolve_card_targets(spec: dict[str, Any] | None, context: ActionContext) -> list[BoardItem]:
    """解析目标规格，返回 BoardItem 列表。"""
    if spec is None:
        return [context.source_item]

    ttype = spec.get("$type", "")

    if ttype == "TTargetCardSelf":
        items = [context.source_item]
        return _filter_conditions(items, spec.get("Conditions"))

    if ttype == "TTargetCardTriggerSource":
        if context.trigger_source:
            items = [context.trigger_source]
            return _filter_conditions(items, spec.get("Conditions"))
        return []

    if ttype == "TTargetCardSection":
        return _resolve_section(spec, context)

    if ttype == "TTargetCardRandom":
        return _resolve_random(spec, context)

    if ttype == "TTargetCardPositional":
        return _resolve_positional(spec, context)

    if ttype == "TTargetCardXMost":
        return _resolve_xmost(spec, context)

    # 未知类型默认返回 source
    return [context.source_item]


def resolve_player_targets(spec: dict[str, Any] | None, context: ActionContext) -> list[PlayerState]:
    """解析目标规格，返回 PlayerState 列表。"""
    if spec is None:
        return [context.owner]

    ttype = spec.get("$type", "")

    if ttype == "TTargetPlayerRelative":
        mode = spec.get("TargetMode", "Self")
        if mode == "Opponent":
            return [context.opponent]
        return [context.owner]

    if ttype == "TTargetPlayerAbsolute":
        mode = spec.get("TargetMode", "Player")
        if mode == "Opponent":
            return [context.opponent]
        return [context.owner]

    return [context.owner]


def _get_section_items(section: str, context: ActionContext, exclude_self: bool = False) -> list[BoardItem]:
    """获取某个区域的所有物品。"""
    items: list[BoardItem] = []

    if section in ("SelfHand", "SelfBoard", "AbsolutePlayerHand"):
        if context.owner_board:
            items = context.owner_board.all_items()
    elif section == "OpponentHand":
        if context.opponent_board:
            items = context.opponent_board.all_items()
    elif section == "AllHands":
        if context.owner_board:
            items.extend(context.owner_board.all_items())
        if context.opponent_board:
            items.extend(context.opponent_board.all_items())
    elif section == "SelfNeighbors":
        if context.owner_board:
            items = context.owner_board.neighbors(context.source_item.position)

    if exclude_self:
        items = [i for i in items if i is not context.source_item]

    return items


def _filter_conditions(items: list[BoardItem], conditions: dict | None) -> list[BoardItem]:
    """应用条件筛选。"""
    if conditions is None:
        return items
    return [item for item in items if cond.evaluate(conditions, item)]


def _resolve_section(spec: dict, context: ActionContext) -> list[BoardItem]:
    """TTargetCardSection: 区域内所有符合条件的卡牌。"""
    section = spec.get("TargetSection", "SelfHand")
    exclude_self = spec.get("ExcludeSelf", False)
    items = _get_section_items(section, context, exclude_self)
    return _filter_conditions(items, spec.get("Conditions"))


def _resolve_random(spec: dict, context: ActionContext) -> list[BoardItem]:
    """TTargetCardRandom: 随机选择卡牌。"""
    section = spec.get("TargetSection", "SelfHand")
    exclude_self = spec.get("ExcludeSelf", False)
    items = _get_section_items(section, context, exclude_self)
    items = _filter_conditions(items, spec.get("Conditions"))

    if not items:
        return []

    # 默认选 1 个
    return [random.choice(items)]


def _resolve_positional(spec: dict, context: ActionContext) -> list[BoardItem]:
    """TTargetCardPositional: 位置相关的卡牌（邻居、左、右等）。"""
    origin = spec.get("Origin", "Self")
    mode = spec.get("TargetMode", "Neighbor")
    include_origin = spec.get("IncludeOrigin", False)

    # 确定原点物品
    if origin == "Self":
        origin_item = context.source_item
    elif origin == "Target" and context.trigger_source:
        origin_item = context.trigger_source
    else:
        origin_item = context.source_item

    board = context.owner_board
    if board is None:
        return []

    items: list[BoardItem] = []

    if mode == "Neighbor":
        items = board.neighbors(origin_item.position)
    elif mode == "Left":
        items = board.left_of(origin_item.position)
    elif mode in ("Right", "RightCard"):
        items = board.right_of(origin_item.position)
    elif mode == "LeftMostCard":
        lm = board.leftmost()
        items = [lm] if lm else []
    elif mode == "RightMostCard":
        rm = board.rightmost()
        items = [rm] if rm else []
    elif mode == "AllLeftCards":
        items = board.all_left(origin_item.position)
    elif mode == "AllRightCards":
        items = board.all_right(origin_item.position)

    if include_origin:
        items.append(origin_item)

    return _filter_conditions(items, spec.get("Conditions"))


def _resolve_xmost(spec: dict, context: ActionContext) -> list[BoardItem]:
    """TTargetCardXMost: 最左/最右的卡牌。"""
    section = spec.get("TargetSection", "SelfHand")
    mode = spec.get("TargetMode", "LeftMostCard")
    exclude_self = spec.get("ExcludeSelf", False)

    items = _get_section_items(section, context, exclude_self)
    items = _filter_conditions(items, spec.get("Conditions"))

    if not items:
        return []

    items.sort(key=lambda x: x.position)

    if mode == "LeftMostCard":
        return [items[0]]
    elif mode == "RightMostCard":
        return [items[-1]]

    return items[:1]
