"""条件评估器。

评估 TCardConditionalTag、TCardConditionalAttribute 等条件，
判断某张卡牌是否满足触发/目标筛选条件。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .board import BoardItem


def evaluate(condition: dict[str, Any] | None, item: BoardItem) -> bool:
    """评估条件是否对指定物品成立。"""
    if condition is None:
        return True

    ctype = condition.get("$type", "")

    if ctype == "TCardConditionalTag":
        return _eval_tag(condition, item)

    if ctype == "TCardConditionalHiddenTag":
        return _eval_hidden_tag(condition, item)

    if ctype == "TCardConditionalAttribute":
        return _eval_attribute(condition, item)

    if ctype == "TCardConditionalAnd":
        return all(evaluate(c, item) for c in condition.get("Conditions", []))

    if ctype == "TCardConditionalOr":
        return any(evaluate(c, item) for c in condition.get("Conditions", []))

    if ctype == "TCardConditionalCanCrit":
        result = item.get_attribute("CritChance", 0) > 0
        return (not result) if condition.get("IsNot", False) else result

    if ctype == "TCardConditionalSize":
        result = (item.card.size or "") == condition.get("Size", "")
        return (not result) if condition.get("IsNot", False) else result

    if ctype == "TCardConditionalHasEnchantment":
        return _eval_has_enchantment(condition, item)

    if ctype == "TCardConditionalTier":
        tiers = condition.get("Tiers", [])
        result = item.tier in tiers
        return (not result) if condition.get("IsNot", False) else result

    if ctype == "TCardConditionalType":
        card_type = condition.get("CardType", "")
        result = item.card.type == card_type
        return (not result) if condition.get("IsNot", False) else result

    if ctype == "TCardConditionalId":
        card_id = condition.get("Id", "")
        result = item.card.id == card_id
        return (not result) if condition.get("IsNot", False) else result

    # 未知条件类型，默认通过
    return True


def _eval_tag(condition: dict, item: BoardItem) -> bool:
    """TCardConditionalTag: 按标签筛选。"""
    tags = condition.get("Tags", [])
    operator = condition.get("Operator", "Any")
    is_not = condition.get("IsNot", False)

    # 也检查 "None" 操作符（意为"不含任何这些标签"）
    if operator == "None":
        result = not any(item.has_tag(t) for t in tags)
    elif operator == "All":
        result = all(item.has_tag(t) for t in tags)
    else:  # "Any"
        result = any(item.has_tag(t) for t in tags)

    return (not result) if is_not else result


def _eval_hidden_tag(condition: dict, item: BoardItem) -> bool:
    """TCardConditionalHiddenTag: 按隐藏标签筛选。"""
    tags = condition.get("Tags", [])
    operator = condition.get("Operator", "Any")

    item_hidden_tags = item.card.hidden_tags

    if operator == "All":
        return all(t in item_hidden_tags for t in tags)
    else:  # "Any"
        return any(t in item_hidden_tags for t in tags)


def _eval_attribute(condition: dict, item: BoardItem) -> bool:
    """TCardConditionalAttribute: 按属性值比较。"""
    attr = condition.get("Attribute", "")
    op = condition.get("ComparisonOperator", "GreaterThan")

    comp_value_spec = condition.get("ComparisonValue", {})
    if isinstance(comp_value_spec, dict):
        comp_value = float(comp_value_spec.get("Value", 0))
    else:
        comp_value = float(comp_value_spec)

    actual = item.get_attribute(attr, 0)

    if op == "GreaterThan":
        return actual > comp_value
    if op == "GreaterThanOrEqual":
        return actual >= comp_value
    if op == "LessThan":
        return actual < comp_value
    if op == "LessThanOrEqual":
        return actual <= comp_value
    if op == "Equal":
        return actual == comp_value
    if op == "NotEqual":
        return actual != comp_value
    return True


def _eval_has_enchantment(condition: dict, item: BoardItem) -> bool:
    """TCardConditionalHasEnchantment: 是否有附魔。"""
    enchantment = condition.get("Enchantment")
    is_not = condition.get("IsNot", False)

    if enchantment is None:
        # Enchantment=null 意为 "有任何附魔"
        result = item.enchantment is not None
    else:
        result = item.enchantment == enchantment

    return (not result) if is_not else result
