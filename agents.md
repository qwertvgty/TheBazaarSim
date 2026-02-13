# The Bazaar 战斗模拟器 — 项目上下文文档

> 供新对话窗口快速了解项目全貌。上次更新: 2026-02-10

## 项目目标

为 The Bazaar（卡牌肉鸽自走棋）构建战斗模拟器，用于阵容组建指导和数值分析。

---

## 项目结构 (2543 行 Python)

```
TheBazaar/
├── bazaar/
│   ├── __init__.py
│   ├── models.py           # (244行) 数据模型: Card, Ability, Aura, Enchantment, TierData
│   ├── scraper.py          # (194行) bazaardb.gg 数据抓取 (Next.js Server Actions)
│   ├── db.py               # (152行) CardDB 本地数据库 (加载/查询/筛选)
│   └── engine/
│       ├── __init__.py
│       ├── values.py       # (211行) 值解析器 + ActionContext 上下文
│       ├── conditions.py   # (136行) 8种条件评估 (Tag/Attribute/And/Or/Size...)
│       ├── player.py       # (185行) PlayerState (HP/Shield/Burn/Poison/Regen)
│       ├── board.py        # (225行) BoardItem + Board (冷却/弹药/冻结/位置)
│       ├── targets.py      # (191行) 7种目标解析 (Self/Random/Section/Positional...)
│       ├── actions.py      # (337行) 20种动作执行 (Damage/Shield/Heal/Burn/Poison...)
│       ├── triggers.py     # (221行) 19种事件触发 + 优先级排序 + 级联保护(深度10)
│       └── combat.py       # (303行) CombatEngine 主循环 (Tick-based 100ms + Aura)
├── scripts/
│   ├── scrape_cards.py     # 抓取脚本 (--full 完整模式约8分钟)
│   ├── query_cards.py      # 查询工具 (search/hero/tag/card/triggers/actions)
│   └── simulate.py         # (144行) CLI 模拟器入口
├── data/
│   └── raw/
│       └── cards_full.json # 1534张卡牌完整数据 (~70MB, 含abilities/auras)
├── ROADMAP.md              # 开发路线图
├── agents.md               # 本文件
└── .gitignore
```

---

## 数据层 (Phase 1 ✅ 已完成)

### 数据来源: bazaardb.gg

**不是 REST API**，使用 Next.js Server Actions (RSC flight 协议):

| Server Action | 用途 | Action ID (可能随部署变化) |
|---|---|---|
| `search` | 分页列表, 10条/页 | `40ef127d20df8faf4bef1c615162215e3d9d6288fd` |
| `getCard` | 单卡完整数据 | `6018751526b80c61aaad8f84289f50e87297dc514f` |

**请求方式**: POST `https://bazaardb.gg/`，Header: `Accept: text/x-component`, `Next-Action: {id}`
**响应格式**: RSC flight text, 第 `1:` 行包含 JSON 数据
**自动发现**: `BazaarScraper.discover_action_ids()` 可从 JS chunks 中提取最新 ID

### 数据统计

| 维度 | 数量 |
|------|------|
| 卡牌总数 | 1534 |
| 物品 (Item) | 923 |
| 技能 (Skill) | 383 |
| 战斗遭遇 (CombatEncounter) | 120 |
| 事件遭遇 (EventEncounter) | 108 |
| 触发类型 | 38 种 |
| 动作类型 | 34 种 |
| 附魔种类 | 12 种 (Golden/Heavy/Icy/Turbo/Shielded/Restorative/Toxic/Fiery/Shiny/Deadly/Radiant/Obsidian) |
| 英雄 | Vanessa, Pygmalien, Dooley, Mak, Stelle, Jules + Common |

### 核心数据模型 (models.py)

```python
Card:          id, type, name, size, base_tier, heroes, tags, base_attributes, tiers, abilities, auras, enchantments
Ability:       id, trigger(dict), action(dict), active_in, priority, works_in
Aura:          id, action(dict), active_in
Enchantment:   name, attributes, abilities, auras, tags
TierData:      ability_ids, aura_ids, override_attributes, active_tooltips
```

- `Card.get_attributes(tier)` 合并 base + override
- `Card.from_raw(dict)` 从 API JSON 构建
- Ability/Aura 的 trigger/action 保留原始 dict，由 engine 模块解析

---

## 战斗引擎 (Phase 2 ✅ 已完成)

### 游戏机制要点

- **棋盘**: 10格位, 物品占 1/2/3 格 (Small/Medium/Large)
- **战斗流程**: 自动进行, 物品按 CooldownMax(ms) 触发, Tick=100ms
- **伤害计算**: 先扣 Shield 再扣 HP
- **灼烧**: 每0.5秒tick, 伤害衰减5%, 最低衰减1%
- **中毒**: 每秒tick, 恒定伤害, 无视Shield
- **吸血**: 物品属性 `Lifesteal: 100` = 100%伤害转治疗
- **Haste/Charge**: 加速冷却 (减少cooldown_remaining)
- **Slow**: 增加cooldown_remaining
- **Freeze**: 暂停冷却指定毫秒
- **Multicast**: 触发时执行 N 次
- **Crit**: CritChance% 概率, 效果翻倍
- **Ammo**: AmmoMax, 用完后禁用
- **Priority**: Immediate > Highest > High > Medium > Low > Lowest

### 引擎架构

```
CombatEngine.simulate()
  ├── _apply_auras()          # 战斗前: 计算 Aura 被动属性修改
  ├── emit("OnFightStarted")  # 广播战斗开始
  ├── 主循环 (每tick 100ms):
  │   ├── _tick_side(A)       # 推进A方冷却, 就绪则 fire_item()
  │   ├── _tick_side(B)
  │   └── tick_effects()      # Burn/Poison/Regen 每秒tick
  └── 判定胜负
```

**fire_item 流程**:
1. 计算 Multicast 次数
2. 每次: 暴击判定 → emit("OnCardFired") → emit("OnCardCritted")
3. 消耗弹药
4. 重置冷却
5. emit("OnItemUsed") 让其他物品响应

**动作执行时的数值来源**:
- 若 action.ReferenceValue != null → ValueResolver 解析动态值
- 若 ReferenceValue == null → 从物品属性读取 (DamageAmount → TActionPlayerDamage 等)
- 最终 × crit_multiplier

### 关键发现

1. **Aura 系统至关重要**: 很多物品的核心数值来自 Aura (如 Massive Cleaver 的伤害 = 15% 最大血量)
2. **DamageAmount=0 不代表没伤害**: 可能通过 Aura 的 TReferenceValuePlayerAttribute 动态计算
3. **getCard API 必须用 UUID**: 按名称查询不可靠（某些名称返回 $undefined）
4. **Server Action ID 会变**: 网站重新部署后需要重新发现

### 已实现的 Action 类型 (20/34)

TActionPlayerDamage, TActionPlayerShieldApply, TActionPlayerHeal,
TActionPlayerBurnApply, TActionPlayerPoisonApply, TActionPlayerRegenApply,
TActionCardHaste, TActionCardSlow, TActionCardFreeze, TActionCardCharge,
TActionCardModifyAttribute, TActionCardDisable, TActionCardForceUse,
TActionCardFlyingStart, TActionCardFlyingStop, TActionCardFlyingToggle,
TActionAnd, TActionPlayerBurnRemove, TActionPlayerPoisonRemove,
TActionPlayerModifyAttribute

### 已实现的 Trigger 类型 (19/38)

OnCardFired, OnItemUsed, OnCardCritted, OnFightStarted, OnFightEnded,
OnCardPerformed{Slow,Burn,Freeze,Poison,Haste,Heal,Shield,Regen},
OnPlayerAttributeChanged, OnCardAttributeChanged,
OnCardStarted/StoppedFlying, OnBeforeItemUsed, OnPlayerDied

---

## CLI 使用方式

```bash
# 数据抓取 (首次或游戏版本更新后)
python scripts/scrape_cards.py              # 轻量数据 (~1分钟)
python scripts/scrape_cards.py --full       # 完整数据 (~8分钟)
python scripts/scrape_cards.py --full --discover  # 自动发现最新API ID

# 卡牌查询
python scripts/query_cards.py                        # 数据库统计
python scripts/query_cards.py search "sword"         # 模糊搜索
python scripts/query_cards.py hero Vanessa           # 按英雄筛选
python scripts/query_cards.py card "Knife Sharpener" # 卡牌详情
python scripts/query_cards.py triggers               # 触发类型统计
python scripts/query_cards.py actions                # 动作类型统计

# 战斗模拟 (格式: "名称" 或 "名称:品阶" 或 "名称:品阶:附魔")
python scripts/simulate.py --p1 "Massive Cleaver:Diamond" --p2 "Vampire Squid:Diamond" --verbose
python scripts/simulate.py --p1 "物品1,物品2,物品3" --p2 "物品4,物品5" --runs 1000
python scripts/simulate.py --p1 "Knife Sharpener:Gold:Turbo" --p2 "Vampire Squid" --health 1000
```

---

## 待完成 (Phase 3-5)

### Phase 3: 完整关键词系统
- [ ] 未实现的 14 种 Action: TActionGameSpawnCards, TActionCardTransform, TActionCardUpgrade, TActionCardEnchant, TActionCardEnchantRandom, TActionCardRepair, TActionCardReload, TActionCardDestroy, TActionCardTransformDestroyed, TActionCardAddTagsBySource, TActionCardAddTagsRandom, TActionCardBeginSandstorm, TActionGameDealCards, TActionPlayerReviveHeal
- [ ] 未实现的 19 种 Trigger: TTriggerOnCardSold, TTriggerOnCardPurchased, TTriggerOnDayStarted, TTriggerOnEncounterCardsDealt, TTriggerOnBeforeCardDestroyed, TTriggerOnCardUpgraded, TTriggerOnCardTransformed, TTriggerOnCardRepaired, TTriggerOnCardReloaded 等
- [ ] TReferenceValueCardTagCount, TReferenceValueCardAttributeAggregate, TReferenceValuePlayerAttributeChange
- [ ] 技能卡 (Skill) 的特殊处理
- [ ] 怪物战斗系统

### Phase 4: CLI 版模拟 + 批量对战统计
- [ ] 阵容推荐 (给定英雄+可用物品池, 输出最优组合)
- [ ] 对战矩阵 (多个阵容两两对战统计)
- [ ] DPS 计算器 (理论输出/秒)

### Phase 5: Web UI + 可视化
- [x] Streamlit / PyQt 棋盘编辑器
- [x] 战斗回放 (时间轴 + 血量曲线)
- [x] 数据图表

---

## 当前游戏版本

Patch 11.0 (Hotfix Feb 6, 2026)
