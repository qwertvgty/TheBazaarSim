"""动作执行器。

分发并执行 15 种核心 Action 类型。
"""

from __future__ import annotations

import logging
from typing import Any

from .values import ActionContext, resolve_value
from . import targets

logger = logging.getLogger(__name__)


def _log(context: ActionContext, msg: str) -> None:
    """通过引擎输出动作日志。"""
    if context.engine:
        context.engine.log_action(msg)


def _state(context: ActionContext, player) -> str:
    """获取玩家状态摘要。"""
    if context.engine:
        return context.engine.player_state_str(player)
    return ""


def _dn(item) -> str:
    """获取物品中文显示名。"""
    return getattr(item, 'display_name', item.name)

# Action $type → 属性名映射（当 ReferenceValue 为 null 时，从物品自身属性读取）
_ACTION_DEFAULT_ATTR = {
    "TActionPlayerDamage": "DamageAmount",
    "TActionPlayerShieldApply": "ShieldApplyAmount",
    "TActionPlayerHeal": "HealAmount",
    "TActionPlayerBurnApply": "BurnApplyAmount",
    "TActionPlayerPoisonApply": "PoisonApplyAmount",
    "TActionPlayerRegenApply": "RegenApplyAmount",
    "TActionCardHaste": "HasteAmount",
    "TActionCardSlow": "SlowAmount",
    "TActionCardFreeze": "FreezeAmount",
    "TActionCardCharge": "ChargeAmount",
}


def execute_action(action: dict[str, Any], context: ActionContext) -> None:
    """执行一个 Action。"""
    if not action:
        return

    atype = action.get("$type", "")

    handler = _ACTION_HANDLERS.get(atype)
    if handler:
        handler(action, context)
    else:
        logger.debug(f"未实现的动作类型: {atype}")


def _get_action_amount(action: dict, context: ActionContext, default_attr: str | None = None) -> float:
    """获取动作数值。优先使用 ReferenceValue，否则从物品属性读取。"""
    ref_value = action.get("ReferenceValue")
    if ref_value is not None:
        amount = resolve_value(ref_value, context)
    elif default_attr:
        amount = context.source_item.get_attribute(default_attr, 0)
    else:
        atype = action.get("$type", "")
        attr_name = _ACTION_DEFAULT_ATTR.get(atype)
        if attr_name:
            amount = context.source_item.get_attribute(attr_name, 0)
        else:
            amount = 0.0

    # 应用暴击倍率
    return amount * context.crit_multiplier


# ── 玩家效果动作 ──────────────────────────────────────────────────────

def _action_player_damage(action: dict, context: ActionContext) -> None:
    """TActionPlayerDamage: 对玩家造成伤害。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        actual = player.take_damage(amount, _dn(context.source_item))
        _log(context, f"对 {player.name} 造成 {int(amount)} 伤害 | {player.name}: {_state(context, player)}")

        # 吸血
        lifesteal = context.source_item.get_attribute("Lifesteal", 0)
        if lifesteal > 0 and actual > 0:
            heal_amount = int(actual * lifesteal / 100)
            context.owner.heal(heal_amount, f"{_dn(context.source_item)}(吸血)")
            _log(context, f"吸血恢复 {heal_amount} 生命 | {context.owner.name}: {_state(context, context.owner)}")


def _action_player_shield(action: dict, context: ActionContext) -> None:
    """TActionPlayerShieldApply: 施加护盾。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        player.apply_shield(amount, _dn(context.source_item))
        _log(context, f"为 {player.name} 施加 {int(amount)} 护盾 | {player.name}: {_state(context, player)}")

    # 触发 OnCardPerformedShield
    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedShield", context)


def _action_player_heal(action: dict, context: ActionContext) -> None:
    """TActionPlayerHeal: 治疗。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        actual = player.heal(amount, _dn(context.source_item))
        if actual > 0:
            _log(context, f"治疗 {player.name} {actual} 生命 | {player.name}: {_state(context, player)}")

    # 触发 OnCardPerformedHeal
    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedHeal", context)


def _action_player_burn(action: dict, context: ActionContext) -> None:
    """TActionPlayerBurnApply: 施加灼烧。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        player.apply_burn(amount, _dn(context.source_item))
        _log(context, f"对 {player.name} 施加 {int(amount)} 灼烧 | {player.name}: {_state(context, player)}")

    # 触发 OnCardPerformedBurn
    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedBurn", context)


def _action_player_poison(action: dict, context: ActionContext) -> None:
    """TActionPlayerPoisonApply: 施加中毒。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        player.apply_poison(amount, _dn(context.source_item))
        _log(context, f"对 {player.name} 施加 {int(amount)} 剧毒 | {player.name}: {_state(context, player)}")

    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedPoison", context)


def _action_player_regen(action: dict, context: ActionContext) -> None:
    """TActionPlayerRegenApply: 施加再生。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        player.apply_regen(amount, _dn(context.source_item))
        _log(context, f"对 {player.name} 施加 {int(amount)} 再生 | {player.name}: {_state(context, player)}")

    # 触发 OnCardPerformedRegen
    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedRegen", context)


# ── 卡牌效果动作 ──────────────────────────────────────────────────────

def _action_card_haste(action: dict, context: ActionContext) -> None:
    """TActionCardHaste: 加速卡牌冷却。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.charge(amount)
        _log(context, f"加速 {_dn(item)} {amount:.0f}ms (剩余冷却 {item.cooldown_remaining:.0f}ms)")

    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedHaste", context)


def _action_card_slow(action: dict, context: ActionContext) -> None:
    """TActionCardSlow: 减缓卡牌冷却。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.cooldown_remaining += amount
        _log(context, f"减速 {_dn(item)} {amount:.0f}ms (冷却 {item.cooldown_remaining:.0f}ms)")

    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedSlow", context)


def _action_card_freeze(action: dict, context: ActionContext) -> None:
    """TActionCardFreeze: 冻结卡牌。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.freeze(amount)
        _log(context, f"冻结 {_dn(item)} {amount:.0f}ms")

    if context.engine:
        context.engine.trigger_system.emit("OnCardPerformedFreeze", context)


def _action_card_charge(action: dict, context: ActionContext) -> None:
    """TActionCardCharge: 充能卡牌（加速冷却）。"""
    amount = _get_action_amount(action, context)
    if amount <= 0:
        return

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.charge(amount)
        _log(context, f"充能 {_dn(item)} {amount:.0f}ms (剩余冷却 {item.cooldown_remaining:.0f}ms)")


def _action_card_modify_attribute(action: dict, context: ActionContext) -> None:
    """TActionCardModifyAttribute: 修改卡牌属性。"""
    attr_type = action.get("AttributeType", "")
    operation = action.get("Operation", "Add")

    # 获取修改值
    value_spec = action.get("Value")
    if value_spec:
        amount = resolve_value(value_spec, context)
    else:
        amount = 0.0

    amount *= context.crit_multiplier

    # 获取持续时间
    duration_spec = action.get("Duration")
    duration = "UntilEndOfCombat"
    if duration_spec:
        duration = duration_spec.get("DurationType", "UntilEndOfCombat")

    from .combat import _ATTR_ZH, _OP_ZH
    attr_zh = _ATTR_ZH.get(attr_type, attr_type)
    op_zh = _OP_ZH.get(operation, operation)

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        if duration == "Permanent":
            # 永久修改基础属性
            old = item.get_attribute(attr_type, 0)
            if operation == "Add":
                item.set_base_attribute(attr_type, old + amount)
            elif operation == "Multiply":
                item.set_base_attribute(attr_type, old * amount)
            elif operation == "Subtract":
                item.set_base_attribute(attr_type, old - amount)
            _log(context, f"永久修改 {_dn(item)} {attr_zh}{op_zh}{amount:.0f} (新值: {item.get_attribute(attr_type, 0):.0f})")
        else:
            # 临时修改
            item.add_temp_modifier(attr_type, amount, operation, duration)
            _log(context, f"修改 {_dn(item)} {attr_zh}{op_zh}{amount:.0f}")


def _action_card_disable(action: dict, context: ActionContext) -> None:
    """TActionCardDisable: 禁用卡牌。"""
    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.is_disabled = True
        _log(context, f"禁用 {_dn(item)}")


def _action_card_force_use(action: dict, context: ActionContext) -> None:
    """TActionCardForceUse: 强制触发卡牌。"""
    if not context.engine:
        return

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        _log(context, f"强制触发 {_dn(item)}")
        context.engine.fire_item(item, context.owner, context.opponent,
                                  context.owner_board, context.opponent_board)


def _action_card_flying_start(action: dict, context: ActionContext) -> None:
    """TActionCardFlyingStart: 开始飞行。"""
    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        if not item.is_flying:
            item.is_flying = True
            _log(context, f"{_dn(item)} 开始飞行")
            if context.engine:
                context.engine.trigger_system.emit("OnCardStartedFlying", context)


def _action_card_flying_stop(action: dict, context: ActionContext) -> None:
    """TActionCardFlyingStop: 停止飞行。"""
    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        if item.is_flying:
            item.is_flying = False
            _log(context, f"{_dn(item)} 停止飞行")
            if context.engine:
                context.engine.trigger_system.emit("OnCardStoppedFlying", context)


def _action_card_flying_toggle(action: dict, context: ActionContext) -> None:
    """TActionCardFlyingToggle: 切换飞行状态。"""
    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items:
        item.is_flying = not item.is_flying
        status = "开始飞行" if item.is_flying else "停止飞行"
        _log(context, f"{_dn(item)} {status}")
        if context.engine:
            event = "OnCardStartedFlying" if item.is_flying else "OnCardStoppedFlying"
            context.engine.trigger_system.emit(event, context)


def _action_and(action: dict, context: ActionContext) -> None:
    """TActionAnd: 顺序执行多个子动作。"""
    for sub_action in action.get("Actions", []):
        execute_action(sub_action, context)


def _action_player_burn_remove(action: dict, context: ActionContext) -> None:
    """TActionPlayerBurnRemove: 移除灼烧。"""
    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        if player.burn_amount > 0:
            _log(context, f"移除 {player.name} 全部灼烧 ({player.burn_amount}层)")
        player.burn_amount = 0


def _action_player_poison_remove(action: dict, context: ActionContext) -> None:
    """TActionPlayerPoisonRemove: 移除中毒。"""
    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        if player.poison_stacks:
            _log(context, f"移除 {player.name} 全部剧毒")
        player.poison_stacks.clear()


def _action_player_modify_attribute(action: dict, context: ActionContext) -> None:
    """TActionPlayerModifyAttribute: 修改玩家属性。"""
    from .combat import _ATTR_ZH, _OP_ZH
    attr_type = action.get("AttributeType", "")
    operation = action.get("Operation", "Add")

    value_spec = action.get("Value")
    amount = resolve_value(value_spec, context) if value_spec else 0.0

    attr_zh = _ATTR_ZH.get(attr_type, attr_type)
    op_zh = _OP_ZH.get(operation, operation)

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        if attr_type == "HealthMax":
            if operation == "Add":
                player.health_max += int(amount)
                player.health += int(amount)
            elif operation == "Multiply":
                player.health_max = int(player.health_max * amount)
            _log(context, f"修改 {player.name} {attr_zh}{op_zh}{amount:.0f} (当前: {player.health}/{player.health_max})")


def _action_card_reload(action: dict, context: ActionContext) -> None:
    """TActionCardReload: 装填弹药。

    Value → 每次装填量 (null 则读 ReloadAmount 属性)
    TargetCount → 最大装填目标数 (null 则读 ReloadTargets 属性)
    """
    # 装填量
    value_spec = action.get("Value")
    if value_spec is not None:
        amount = int(resolve_value(value_spec, context))
    else:
        amount = int(context.source_item.get_attribute("ReloadAmount", 1))

    # 目标数量上限
    tc_spec = action.get("TargetCount")
    if tc_spec is not None:
        max_targets = int(resolve_value(tc_spec, context))
    else:
        max_targets = int(context.source_item.get_attribute("ReloadTargets", 1))

    target_items = targets.resolve_card_targets(action.get("Target"), context)
    for item in target_items[:max_targets]:
        item.reload(amount)
        _log(context, f"装填 {_dn(item)} +{amount}弹药 (当前: {item.ammo}/{item.ammo_max})")


def _action_player_revive_heal(action: dict, context: ActionContext) -> None:
    """TActionPlayerReviveHeal: 复活并治疗。

    当玩家死亡时触发，将血量恢复至 HealAmount。
    """
    amount = _get_action_amount(action, context, default_attr="HealAmount")
    if amount <= 0:
        return

    target_players = targets.resolve_player_targets(action.get("Target"), context)
    for player in target_players:
        # 复活: 直接设置血量（绕过 heal 的 health<=0 无效问题）
        player.health = min(player.health_max, int(amount))
        _log(context, f"复活 {player.name}! 血量恢复至 {player.health}")


# ── Handler 注册表 ────────────────────────────────────────────────────

_ACTION_HANDLERS = {
    "TActionPlayerDamage": _action_player_damage,
    "TActionPlayerShieldApply": _action_player_shield,
    "TActionPlayerHeal": _action_player_heal,
    "TActionPlayerBurnApply": _action_player_burn,
    "TActionPlayerPoisonApply": _action_player_poison,
    "TActionPlayerRegenApply": _action_player_regen,
    "TActionCardHaste": _action_card_haste,
    "TActionCardSlow": _action_card_slow,
    "TActionCardFreeze": _action_card_freeze,
    "TActionCardCharge": _action_card_charge,
    "TActionCardModifyAttribute": _action_card_modify_attribute,
    "TActionCardDisable": _action_card_disable,
    "TActionCardForceUse": _action_card_force_use,
    "TActionCardFlyingStart": _action_card_flying_start,
    "TActionCardFlyingStop": _action_card_flying_stop,
    "TActionCardFlyingToggle": _action_card_flying_toggle,
    "TActionAnd": _action_and,
    "TActionPlayerBurnRemove": _action_player_burn_remove,
    "TActionPlayerPoisonRemove": _action_player_poison_remove,
    "TActionPlayerModifyAttribute": _action_player_modify_attribute,
    "TActionCardReload": _action_card_reload,
    "TActionPlayerReviveHeal": _action_player_revive_heal,
}
