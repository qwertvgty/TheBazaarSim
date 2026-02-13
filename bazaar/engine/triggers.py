"""触发系统。

事件广播机制：当游戏事件发生时，检查所有物品的能力是否响应，
按优先级排序执行。支持触发级联（最大深度 10）。
"""

from __future__ import annotations

import logging
from typing import Any

from . import conditions as cond
from .actions import execute_action
from .values import ActionContext

logger = logging.getLogger(__name__)

MAX_CASCADE_DEPTH = 10
INTERNAL_TRIGGER_CD_MS = 250  # 每个物品的被动触发内置冷却

# 不受内置 CD 限制的事件（物品自身触发 / 全局事件 / 死亡处理）
_CD_EXEMPT_EVENTS = frozenset({
    "OnCardFired", "OnCardCritted",
    "OnFightStarted", "OnFightEnded",
    "OnPlayerDied",
})

# 优先级排序（数值越小越先执行）
PRIORITY_ORDER = {
    "Immediate": 0,
    "Highest": 1,
    "High": 2,
    "Medium": 3,
    "Low": 4,
    "Lowest": 5,
}

# 事件类型 → Trigger $type 映射
EVENT_TO_TRIGGER = {
    "OnCardFired": "TTriggerOnCardFired",
    "OnItemUsed": "TTriggerOnItemUsed",
    "OnCardCritted": "TTriggerOnCardCritted",
    "OnFightStarted": "TTriggerOnFightStarted",
    "OnFightEnded": "TTriggerOnFightEnded",
    "OnCardPerformedSlow": "TTriggerOnCardPerformedSlow",
    "OnCardPerformedBurn": "TTriggerOnCardPerformedBurn",
    "OnCardPerformedFreeze": "TTriggerOnCardPerformedFreeze",
    "OnCardPerformedPoison": "TTriggerOnCardPerformedPoison",
    "OnCardPerformedHaste": "TTriggerOnCardPerformedHaste",
    "OnCardPerformedHeal": "TTriggerOnCardPerformedHeal",
    "OnCardPerformedShield": "TTriggerOnCardPerformedShield",
    "OnCardPerformedRegen": "TTriggerOnCardPerformedRegen",
    "OnPlayerAttributeChanged": "TTriggerOnPlayerAttributeChanged",
    "OnCardAttributeChanged": "TTriggerOnCardAttributeChanged",
    "OnCardStartedFlying": "TTriggerOnCardStartedFlying",
    "OnCardStoppedFlying": "TTriggerOnCardStoppedFlying",
    "OnBeforeItemUsed": "TTriggerOnBeforeItemUsed",
    "OnPlayerDied": "TTriggerOnPlayerDied",
}


class TriggerSystem:
    """事件触发系统。"""

    def __init__(self, engine: Any):
        self.engine = engine

    def emit(self, event_type: str, context: ActionContext) -> None:
        """广播事件，收集并按优先级执行所有响应能力。"""
        if context.cascade_depth >= MAX_CASCADE_DEPTH:
            logger.debug(f"触发级联深度超限 ({MAX_CASCADE_DEPTH})，跳过 {event_type}")
            return

        trigger_type = EVENT_TO_TRIGGER.get(event_type, event_type)

        # OnPlayerDied 事件允许在死亡状态下执行（复活机制）
        allow_dead = event_type == "OnPlayerDied"

        # 收集所有响应此事件的能力
        pending: list[tuple[int, Any, Any, ActionContext]] = []

        # 检查 owner 方所有物品
        if context.owner_board:
            for item in context.owner_board.all_items():
                if item.is_disabled or item.is_flying:
                    continue
                for ability in item.get_active_abilities():
                    if self._matches_trigger(ability.trigger, trigger_type, item, context):
                        priority = PRIORITY_ORDER.get(ability.priority, 3)
                        item_ctx = ActionContext(
                            source_item=item,
                            owner=context.owner,
                            opponent=context.opponent,
                            owner_board=context.owner_board,
                            opponent_board=context.opponent_board,
                            trigger_source=context.source_item,
                            crit_multiplier=1.0,  # 响应触发不继承暴击
                            cascade_depth=context.cascade_depth + 1,
                            engine=self.engine,
                        )
                        pending.append((priority, id(item), ability, item_ctx))

        # 检查 opponent 方所有物品（某些触发也会响应对手的事件）
        if context.opponent_board:
            for item in context.opponent_board.all_items():
                if item.is_disabled or item.is_flying:
                    continue
                for ability in item.get_active_abilities():
                    if self._matches_trigger(ability.trigger, trigger_type, item, context, is_opponent=True):
                        priority = PRIORITY_ORDER.get(ability.priority, 3)
                        # 对手物品的 owner/opponent 互换
                        item_ctx = ActionContext(
                            source_item=item,
                            owner=context.opponent,
                            opponent=context.owner,
                            owner_board=context.opponent_board,
                            opponent_board=context.owner_board,
                            trigger_source=context.source_item,
                            crit_multiplier=1.0,
                            cascade_depth=context.cascade_depth + 1,
                            engine=self.engine,
                        )
                        pending.append((priority, id(item), ability, item_ctx))

        # 按优先级排序执行
        pending.sort(key=lambda x: x[0])
        current_time = self.engine._time_ms if self.engine else 0
        check_cd = event_type not in _CD_EXEMPT_EVENTS

        for _, _, ability, item_ctx in pending:
            if not allow_dead and (item_ctx.owner.is_dead or item_ctx.opponent.is_dead):
                break
            # 内置触发 CD 检查
            item = item_ctx.source_item
            if check_cd and (current_time - item.last_trigger_ms) < INTERNAL_TRIGGER_CD_MS:
                continue
            execute_action(ability.action, item_ctx)
            if check_cd:
                item.last_trigger_ms = current_time

    def _matches_trigger(
        self,
        trigger: dict[str, Any],
        event_trigger_type: str,
        item: Any,
        context: ActionContext,
        is_opponent: bool = False,
    ) -> bool:
        """检查触发规格是否匹配当前事件。"""
        ttype = trigger.get("$type", "")

        # TTriggerOr: 任一子触发匹配即可
        if ttype == "TTriggerOr":
            return any(
                self._matches_trigger(sub, event_trigger_type, item, context, is_opponent)
                for sub in trigger.get("Triggers", [])
            )

        # 类型不匹配
        if ttype != event_trigger_type:
            return False

        # TTriggerOnCardFired: 只有自身触发
        if ttype == "TTriggerOnCardFired":
            return item is context.source_item and not is_opponent

        # TTriggerOnItemUsed: 其他物品使用时触发
        if ttype == "TTriggerOnItemUsed":
            if is_opponent:
                return False
            subject = trigger.get("Subject")
            if subject:
                return self._matches_subject(subject, context.source_item, item)
            return item is not context.source_item

        # TTriggerOnFightStarted / OnFightEnded: 所有物品都响应
        if ttype in ("TTriggerOnFightStarted", "TTriggerOnFightEnded"):
            return not is_opponent

        # TTriggerOnCardPerformed*: 检查 Subject 条件
        if ttype.startswith("TTriggerOnCardPerformed"):
            subject = trigger.get("Subject")
            if subject:
                return self._matches_subject(subject, context.source_item, item)
            return not is_opponent

        # TTriggerOnCardCritted: 只有自身暴击时触发
        if ttype == "TTriggerOnCardCritted":
            return item is context.source_item and not is_opponent

        # TTriggerOnPlayerAttributeChanged / OnCardAttributeChanged
        if ttype in ("TTriggerOnPlayerAttributeChanged", "TTriggerOnCardAttributeChanged"):
            return not is_opponent

        # TTriggerOnPlayerDied: 检查 Subject (通常限定"自己死亡"时触发)
        if ttype == "TTriggerOnPlayerDied":
            if is_opponent:
                return False
            subject = trigger.get("Subject")
            if subject:
                return self._matches_player_subject(subject, context, is_opponent)
            return True

        # TTriggerOnCardStartedFlying / OnCardStoppedFlying
        if ttype in ("TTriggerOnCardStartedFlying", "TTriggerOnCardStoppedFlying"):
            return not is_opponent

        # TTriggerOnBeforeItemUsed
        if ttype == "TTriggerOnBeforeItemUsed":
            if is_opponent:
                return False
            subject = trigger.get("Subject")
            if subject:
                return self._matches_subject(subject, context.source_item, item)
            return item is not context.source_item

        # 默认不匹配
        return False

    def _matches_subject(self, subject: dict, source_item: Any, listener_item: Any) -> bool:
        """检查 Subject 规格（谁触发了事件）是否匹配。"""
        stype = subject.get("$type", "")

        if stype == "TTargetCardSelf":
            return source_item is listener_item

        if stype in ("TTargetCardSection", "TTargetCardRandom"):
            section = subject.get("TargetSection", "")
            exclude_self = subject.get("ExcludeSelf", False)

            # Subject 指定 SelfHand 表示"我方棋盘上的物品触发的"
            if section in ("SelfHand", "SelfBoard"):
                # source_item 必须是同一方的
                if exclude_self and source_item is listener_item:
                    return False
                # 检查条件
                conditions = subject.get("Conditions")
                if conditions:
                    return cond.evaluate(conditions, source_item)
                return True
            elif section == "OpponentHand":
                conditions = subject.get("Conditions")
                if conditions:
                    return cond.evaluate(conditions, source_item)
                return True

        if stype == "TTargetCardPositional":
            from .board import Board
            mode = subject.get("TargetMode", "Neighbor")
            # 检查 source_item 是否在 listener_item 的指定位置
            if mode == "Neighbor":
                return abs(source_item.position - listener_item.position) == 1
            elif mode == "Left":
                return source_item.position == listener_item.position - 1
            elif mode == "Right":
                return source_item.position == listener_item.position + 1

            conditions = subject.get("Conditions")
            if conditions:
                return cond.evaluate(conditions, source_item)
            return True

        return True

    def _matches_player_subject(self, subject: dict, context: ActionContext, is_opponent: bool) -> bool:
        """检查 Player Subject 规格是否匹配（用于 OnPlayerDied 等玩家触发）。"""
        stype = subject.get("$type", "")
        if stype == "TTargetPlayerRelative":
            mode = subject.get("TargetMode", "Self")
            if mode == "Self":
                return not is_opponent
            elif mode == "Opponent":
                return is_opponent
        if stype == "TTargetPlayerAbsolute":
            mode = subject.get("TargetMode", "Player")
            if mode == "Player":
                return not is_opponent
            elif mode == "Opponent":
                return is_opponent
        return True
