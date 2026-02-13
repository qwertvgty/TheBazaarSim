"""核心战斗引擎。

Tick-based 战斗模拟，驱动两个玩家的自动战斗过程。
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from typing import Any

from .board import Board, BoardItem
from .player import PlayerState
from .triggers import TriggerSystem
from .actions import execute_action
from .values import ActionContext, resolve_value
from . import targets as target_resolver

logger = logging.getLogger(__name__)

TICK_MS = 100           # 每 tick 100ms
MAX_COMBAT_TIME_MS = 60_000  # 最长战斗 60 秒
DEFAULT_HEALTH = 800

# 属性名中文映射 (用于日志)
_ATTR_ZH = {
    "CooldownMax": "冷却", "DamageAmount": "伤害", "ShieldApplyAmount": "护盾",
    "BurnApplyAmount": "灼烧", "PoisonApplyAmount": "剧毒", "RegenApplyAmount": "再生",
    "HasteAmount": "加速", "SlowAmount": "减速", "FreezeAmount": "冻结",
    "ChargeAmount": "充能", "Multicast": "多重施放", "AmmoMax": "弹药",
    "CritChance": "暴击率", "Lifesteal": "吸血", "HealthMax": "最大生命",
    "HealAmount": "治疗",
}

_OP_ZH = {"Add": "+", "Multiply": "×", "Subtract": "-"}

TIER_ZH = {"Bronze": "铜", "Silver": "银", "Gold": "金", "Diamond": "钻石", "Legendary": "传说"}


@dataclass
class CombatSnapshot:
    """单 tick 的战斗状态快照（用于回放）。"""
    time_ms: int
    a_hp: int
    a_shield: int
    a_burn: float
    a_poison: float
    b_hp: int
    b_shield: int
    b_burn: float
    b_poison: float
    events: list[str] = field(default_factory=list)


@dataclass
class CombatResult:
    """战斗结果。"""
    winner: str            # "player_a" | "player_b" | "draw"
    time_ms: int           # 战斗持续时间
    player_a_hp: int
    player_b_hp: int
    log: list[str] = field(default_factory=list)
    snapshots: list[CombatSnapshot] = field(default_factory=list)


class CombatEngine:
    """战斗引擎。"""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.trigger_system = TriggerSystem(engine=self)
        self._combat_log: list[str] = []
        self._time_ms = 0

        # 当前战斗状态（在 simulate 中初始化）
        self.player_a: PlayerState | None = None
        self.player_b: PlayerState | None = None
        self.board_a: Board | None = None
        self.board_b: Board | None = None

    def simulate(
        self,
        board_a: Board,
        board_b: Board,
        health_a: int = DEFAULT_HEALTH,
        health_b: int = DEFAULT_HEALTH,
    ) -> CombatResult:
        """运行一场战斗模拟。"""
        self.player_a = PlayerState("玩家A", health_a)
        self.player_b = PlayerState("玩家B", health_b)
        self.board_a = board_a
        self.board_b = board_b
        self._combat_log = []
        self._time_ms = 0
        self._snapshots: list[CombatSnapshot] = []
        self._snap_log_cursor = 0

        # 开场信息
        def _fmt_board(board: Board) -> str:
            parts = []
            for item in board.items:
                tier_str = TIER_ZH.get(item.tier, item.tier)
                ench_str = f":{item.enchantment}" if item.enchantment else ""
                cd_str = f" {item.cooldown_max/1000:.1f}s"
                parts.append(f"{item.display_name}({tier_str}{ench_str}{cd_str})")
            return ", ".join(parts)

        self._log(f"═══ 战斗开始 ═══")
        self._log(f"玩家A [{health_a}血量]: {_fmt_board(board_a)}")
        self._log(f"玩家B [{health_b}血量]: {_fmt_board(board_b)}")

        # 应用 Auras（被动属性修改）
        self._apply_auras(self.player_a, self.board_a, self.player_b, self.board_b)
        self._apply_auras(self.player_b, self.board_b, self.player_a, self.board_a)

        # 触发 OnFightStarted
        self._emit_for_both("OnFightStarted")

        # 主循环
        while self._time_ms < MAX_COMBAT_TIME_MS:
            self._time_ms += TICK_MS

            # 持续效果先结算（在物品触发之前，确保新施加的效果不会在同一时刻结算）
            self._tick_effects()

            # 推进双方物品冷却并触发
            self._tick_side(self.player_a, self.player_b, self.board_a, self.board_b)
            if self._check_end():
                break
            self._tick_side(self.player_b, self.player_a, self.board_b, self.board_a)
            if self._check_end():
                break

            # 记录快照
            self._capture_snapshot()

            if self._check_end():
                break

        # 触发 OnFightEnded
        self._emit_for_both("OnFightEnded")

        # 判定胜负
        winner = self._determine_winner()
        winner_zh = {"player_a": "玩家A", "player_b": "玩家B", "draw": "平局"}[winner]
        self._log(f"═══ 战斗结束 @ {self._time_ms/1000:.1f}s ═══")
        self._log(f"胜者: {winner_zh}")
        self._log(f"  玩家A: {self.player_a.health}/{self.player_a.health_max}血量 {self.player_a.shield}护盾")
        self._log(f"  玩家B: {self.player_b.health}/{self.player_b.health_max}血量 {self.player_b.shield}护盾")

        return CombatResult(
            winner=winner,
            time_ms=self._time_ms,
            player_a_hp=self.player_a.health,
            player_b_hp=self.player_b.health,
            log=self._combat_log,
            snapshots=self._snapshots,
        )

    def _tick_side(
        self,
        owner: PlayerState,
        opponent: PlayerState,
        owner_board: Board,
        opponent_board: Board,
    ) -> None:
        """推进一方所有物品的冷却，触发就绪物品。

        所有就绪物品在同一时间触发（无间隔）。
        单个物品的多重施放之间有 250ms 内置冷却。
        """
        # 推进冷却，收集就绪物品
        ready: list[BoardItem] = []
        for item in owner_board.active_items():
            if item.is_disabled or not item.has_cooldown:
                continue
            if item.advance_cooldown(TICK_MS):
                ready.append(item)

        # 触发所有就绪物品（同一时间戳）
        fired_ids: set[int] = set()
        for item in ready:
            if id(item) in fired_ids:
                continue
            fired_ids.add(id(item))

            self.fire_item(item, owner, opponent, owner_board, opponent_board)

            if owner.is_dead or opponent.is_dead:
                break

        # 检查是否有物品被加速（haste/charge）到就绪状态
        for item in owner_board.active_items():
            if (id(item) not in fired_ids
                    and not item.is_disabled
                    and item.has_cooldown
                    and item.cooldown_remaining <= 0):
                fired_ids.add(id(item))
                self.fire_item(item, owner, opponent, owner_board, opponent_board)
                if owner.is_dead or opponent.is_dead:
                    break

    def fire_item(
        self,
        item: BoardItem,
        owner: PlayerState,
        opponent: PlayerState,
        owner_board: Board,
        opponent_board: Board,
    ) -> None:
        """触发一个物品。"""
        multicast = max(1, int(item.get_attribute("Multicast", 1)))

        # 广播 OnBeforeItemUsed（让其他物品在触发前响应）
        before_context = ActionContext(
            source_item=item,
            owner=owner,
            opponent=opponent,
            owner_board=owner_board,
            opponent_board=opponent_board,
            trigger_source=item,
            crit_multiplier=1.0,
            cascade_depth=0,
            engine=self,
        )
        self.trigger_system.emit("OnBeforeItemUsed", before_context)

        for cast in range(multicast):
            # 多重施放之间有 250ms ICD（真实游戏时间，期间持续效果正常结算）
            if cast > 0:
                self._process_sub_tick(250)

            if owner.is_dead or opponent.is_dead:
                break

            # 暴击判定
            crit_chance = item.get_attribute("CritChance", 0)
            is_crit = random.random() * 100 < crit_chance
            crit_mult = 2.0 if is_crit else 1.0

            crit_str = " [暴击!×2]" if is_crit else ""
            mc_str = f" (第{cast+1}/{multicast}次)" if multicast > 1 else ""
            self._log(
                f"[{self._time_ms/1000:.2f}s] {owner.name} {item.display_name} 触发{crit_str}{mc_str}"
                f" | {self.player_state_str(owner)} vs {self.player_state_str(opponent)}"
            )

            context = ActionContext(
                source_item=item,
                owner=owner,
                opponent=opponent,
                owner_board=owner_board,
                opponent_board=opponent_board,
                trigger_source=item,
                crit_multiplier=crit_mult,
                cascade_depth=0,
                engine=self,
            )

            # 执行 TTriggerOnCardFired 能力
            self.trigger_system.emit("OnCardFired", context)

            # 暴击触发
            if is_crit:
                self.trigger_system.emit("OnCardCritted", context)

        # 消耗弹药
        if item.ammo is not None:
            item.ammo -= 1
            if item.ammo <= 0:
                item.is_disabled = True
                self._log(f"  {item.display_name} 弹药耗尽，已禁用")

        # 重置冷却
        item.reset_cooldown()

        # 广播 OnItemUsed（让其他物品响应）
        use_context = ActionContext(
            source_item=item,
            owner=owner,
            opponent=opponent,
            owner_board=owner_board,
            opponent_board=opponent_board,
            trigger_source=item,
            crit_multiplier=1.0,
            cascade_depth=0,
            engine=self,
        )
        self.trigger_system.emit("OnItemUsed", use_context)

    def _emit_for_both(self, event_type: str) -> None:
        """向双方所有物品广播事件。"""
        if self.board_a and self.player_a and self.player_b and self.board_b:
            for item in self.board_a.all_items():
                ctx = ActionContext(
                    source_item=item,
                    owner=self.player_a,
                    opponent=self.player_b,
                    owner_board=self.board_a,
                    opponent_board=self.board_b,
                    engine=self,
                )
                self.trigger_system.emit(event_type, ctx)

            for item in self.board_b.all_items():
                ctx = ActionContext(
                    source_item=item,
                    owner=self.player_b,
                    opponent=self.player_a,
                    owner_board=self.board_b,
                    opponent_board=self.board_a,
                    engine=self,
                )
                self.trigger_system.emit(event_type, ctx)

    def _check_end(self) -> bool:
        """检查战斗是否结束，并在玩家死亡时发射 OnPlayerDied。

        支持复活机制：如果 OnPlayerDied 处理后玩家血量 > 0，
        重置死亡标记，战斗继续。
        """
        ended = False
        if self.player_a and self.player_a.is_dead:
            if not getattr(self.player_a, '_death_emitted', False):
                self.player_a._death_emitted = True
                self._emit_player_died(self.player_a, self.board_a, self.player_b, self.board_b)
                if not self.player_a.is_dead:
                    # 被复活，重置死亡标记以允许再次死亡触发
                    self.player_a._death_emitted = False
                    self._log(f"  {self.player_a.name} 被复活! 血量={self.player_a.health}")
                else:
                    ended = True
            else:
                ended = True
        if self.player_b and self.player_b.is_dead:
            if not getattr(self.player_b, '_death_emitted', False):
                self.player_b._death_emitted = True
                self._emit_player_died(self.player_b, self.board_b, self.player_a, self.board_a)
                if not self.player_b.is_dead:
                    self.player_b._death_emitted = False
                    self._log(f"  {self.player_b.name} 被复活! 血量={self.player_b.health}")
                else:
                    ended = True
            else:
                ended = True
        return ended

    def _emit_player_died(
        self,
        dead_player: PlayerState,
        dead_board: Board,
        other_player: PlayerState,
        other_board: Board,
    ) -> None:
        """向死亡玩家的所有物品广播 OnPlayerDied。"""
        for item in dead_board.all_items():
            ctx = ActionContext(
                source_item=item,
                owner=dead_player,
                opponent=other_player,
                owner_board=dead_board,
                opponent_board=other_board,
                engine=self,
            )
            self.trigger_system.emit("OnPlayerDied", ctx)

    def _determine_winner(self) -> str:
        """判定胜者。"""
        if not self.player_a or not self.player_b:
            return "draw"

        a_dead = self.player_a.is_dead
        b_dead = self.player_b.is_dead

        if a_dead and b_dead:
            return "draw"
        if a_dead:
            return "player_b"
        if b_dead:
            return "player_a"

        # 超时：血量百分比高者胜
        a_pct = self.player_a.health / self.player_a.health_max
        b_pct = self.player_b.health / self.player_b.health_max
        if a_pct > b_pct:
            return "player_a"
        if b_pct > a_pct:
            return "player_b"
        return "draw"

    def _apply_auras(
        self,
        owner: PlayerState,
        owner_board: Board,
        opponent: PlayerState,
        opponent_board: Board,
    ) -> None:
        """应用所有物品的 Aura 被动效果。

        静态值(TFixedValue)在战斗开始时计算一次，作为临时修改器添加。
        动态引用值(TReferenceValueCardAttribute等)作为动态光环修改器，每次读取时重新计算。
        """
        for item in owner_board.all_items():
            for aura in item.get_active_auras():
                action = aura.action
                if not action:
                    continue

                atype = action.get("$type", "")
                if atype != "TAuraActionCardModifyAttribute":
                    continue

                attr_type = action.get("AttributeType", "")
                operation = action.get("Operation", "Add")

                value_spec = action.get("Value")
                context = ActionContext(
                    source_item=item,
                    owner=owner,
                    opponent=opponent,
                    owner_board=owner_board,
                    opponent_board=opponent_board,
                    engine=self,
                )

                # 判断是否为动态引用值
                is_dynamic = value_spec and value_spec.get("$type", "") != "TFixedValue"

                # 解析目标
                target_spec = action.get("Target")
                target_items = target_resolver.resolve_card_targets(target_spec, context)

                if is_dynamic:
                    # 动态引用值：存储为动态光环修改器，每次读取属性时重新计算
                    for target in target_items:
                        target.add_aura_modifier(attr_type, value_spec, operation, context)
                        # 日志：显示公式和当前值
                        current_val = resolve_value(value_spec, context)
                        attr_zh = _ATTR_ZH.get(attr_type, attr_type)
                        formula = self._describe_aura_formula(value_spec)
                        self._log(f"  光环: {item.display_name} → {target.display_name} {attr_zh}={formula} (当前={current_val:.0f})")
                else:
                    # 静态值：计算一次，作为临时修改器
                    amount = resolve_value(value_spec, context) if value_spec else 0.0
                    if amount == 0:
                        continue
                    for target in target_items:
                        target.add_temp_modifier(attr_type, amount, operation)
                        attr_zh = _ATTR_ZH.get(attr_type, attr_type)
                        op_zh = _OP_ZH.get(operation, operation)
                        self._log(f"  光环: {item.display_name} → {target.display_name} {attr_zh}{op_zh}{amount:.0f}")

    @staticmethod
    def _describe_aura_formula(value_spec: dict) -> str:
        """描述动态光环的计算公式（用于日志）。"""
        vtype = value_spec.get("$type", "")
        if vtype == "TReferenceValueCardAttribute":
            attr = value_spec.get("AttributeType", "")
            attr_zh = _ATTR_ZH.get(attr, attr)
            modifier = value_spec.get("Modifier")
            if modifier:
                mod_val = modifier.get("Value", {})
                val = float(mod_val.get("Value", 1)) if isinstance(mod_val, dict) else float(mod_val)
                mode = modifier.get("ModifyMode", "Multiply")
                if mode == "Multiply":
                    return f"{attr_zh}×{val*100:.0f}%"
                elif mode == "Add":
                    return f"{attr_zh}+{val:.0f}"
                elif mode == "Subtract":
                    return f"{attr_zh}-{val:.0f}"
            return attr_zh
        return "动态值"

    def _tick_effects(self) -> None:
        """处理双方玩家的持续效果（灼烧/中毒/再生）。"""
        for evt in self.player_a.tick_effects(TICK_MS):
            self._log(f"  [{self._time_ms/1000:.2f}s] {self.player_a.name} {evt}")
        for evt in self.player_b.tick_effects(TICK_MS):
            self._log(f"  [{self._time_ms/1000:.2f}s] {self.player_b.name} {evt}")

    def _process_sub_tick(self, dt_ms: int) -> None:
        """处理多重施放之间的子 tick（250ms ICD）。

        推进时钟、持续效果和所有物品的冷却，并记录快照。
        """
        self._time_ms += dt_ms

        # 持续效果
        for evt in self.player_a.tick_effects(dt_ms):
            self._log(f"  [{self._time_ms/1000:.2f}s] {self.player_a.name} {evt}")
        for evt in self.player_b.tick_effects(dt_ms):
            self._log(f"  [{self._time_ms/1000:.2f}s] {self.player_b.name} {evt}")

        # 推进所有物品冷却（不触发，触发cd期间正常充能）
        for board in (self.board_a, self.board_b):
            if board:
                for item in board.active_items():
                    if not item.is_disabled and item.has_cooldown:
                        item.advance_cooldown(dt_ms)

        # 子 tick 快照
        self._capture_snapshot()

    def _capture_snapshot(self) -> None:
        """记录当前 tick 的快照。"""
        pa, pb = self.player_a, self.player_b
        if not pa or not pb:
            return
        time_ms = self._time_ms
        # 收集新增的 log
        events = self._combat_log[self._snap_log_cursor:]
        self._snap_log_cursor = len(self._combat_log)
        self._snapshots.append(CombatSnapshot(
            time_ms=time_ms,
            a_hp=pa.health, a_shield=pa.shield,
            a_burn=pa.burn_amount,
            a_poison=sum(e.remaining_ticks for e in pa.poison_stacks),
            b_hp=pb.health, b_shield=pb.shield,
            b_burn=pb.burn_amount,
            b_poison=sum(e.remaining_ticks for e in pb.poison_stacks),
            events=events,
        ))

    def log_action(self, msg: str) -> None:
        """供 actions.py 调用的动作结果日志。"""
        self._log(f"    → {msg}")

    def player_state_str(self, player: PlayerState) -> str:
        """生成玩家状态摘要字符串。"""
        parts = [f"{player.health}/{player.health_max}血量"]
        if player.shield > 0:
            parts.append(f"{player.shield}护盾")
        burn_total = player.burn_amount
        if burn_total > 0:
            parts.append(f"{burn_total:.0f}灼烧")
        poison_total = sum(e.remaining_ticks for e in player.poison_stacks)
        if poison_total > 0:
            parts.append(f"{poison_total}剧毒")
        return " ".join(parts)

    def _log(self, msg: str) -> None:
        self._combat_log.append(msg)
        if self.verbose:
            logger.info(msg)
