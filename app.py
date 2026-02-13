"""The Bazaar 战斗模拟器 — Streamlit Web UI"""

import json
import uuid
from pathlib import Path

import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from bazaar.db import CardDB
from bazaar.engine.board import Board, BoardItem
from bazaar.engine.combat import CombatEngine, CombatResult

# ── 页面配置 ──────────────────────────────────────────────────────────

st.set_page_config(page_title="大巴扎战斗模拟器", layout="wide")

TIERS = ["Bronze", "Silver", "Gold", "Diamond", "Legendary"]
TIER_ZH = {"Bronze": "铜", "Silver": "银", "Gold": "金", "Diamond": "钻石", "Legendary": "传说"}
ENCHANTMENTS = [
    "(None)", "Golden", "Heavy", "Icy", "Turbo", "Shielded",
    "Restorative", "Toxic", "Fiery", "Shiny", "Deadly", "Radiant", "Obsidian",
]

# ── 翻译字典 ──────────────────────────────────────────────────────────

HERO_ZH = {
    "Vanessa": "瓦妮莎", "Pygmalien": "皮格马利恩", "Dooley": "杜利",
    "Mak": "马克", "Stelle": "丝黛儿", "Jules": "朱尔斯",
    "Common": "通用", "???": "???",
}

TYPE_ZH = {
    "Item": "物品", "Skill": "技能",
    "CombatEncounter": "战斗遭遇", "EventEncounter": "事件遭遇",
    "Merchant": "商人", "Trainer": "训练师", "Monster": "怪物",
}

TAG_ZH = {
    "Property": "地产", "Weapon": "武器", "Tool": "工具", "Relic": "遗物",
    "Aquatic": "水系", "Friend": "伙伴", "Dinosaur": "恐龙", "Vehicle": "载具",
    "Tech": "科技", "Loot": "战利品", "Apparel": "服饰", "Dragon": "巨龙",
    "Food": "食物", "Toy": "玩具", "Drone": "无人机", "Reagent": "原料",
    "Core": "核心", "Ray": "射线", "Potion": "药水", "Merchant": "商人",
}

ENCH_ZH = {
    "(None)": "（无）",
    "Golden": "黄金", "Heavy": "沉重", "Icy": "寒冰", "Turbo": "疾速",
    "Shielded": "护盾", "Restorative": "回复", "Toxic": "毒素", "Fiery": "炽焰",
    "Shiny": "闪亮", "Deadly": "致命", "Radiant": "辉耀", "Obsidian": "黑曜石",
}

SIZE_ZH = {"Small": "小", "Medium": "中", "Large": "大"}

ATTR_ZH = {
    "CooldownMax": "冷却时间", "DamageAmount": "伤害", "ShieldApplyAmount": "护盾",
    "HealAmount": "治疗", "BurnApplyAmount": "灼烧", "PoisonApplyAmount": "剧毒",
    "RegenApplyAmount": "生命再生", "HasteAmount": "加速", "HasteTargets": "加速目标数",
    "SlowAmount": "减速", "SlowTargets": "减速目标数", "FreezeAmount": "冻结",
    "ChargeAmount": "充能", "ChargeTargets": "充能目标数", "Multicast": "多重施放",
    "AmmoMax": "弹药上限", "CritChance": "暴击率", "Lifesteal": "吸血",
    "BuyPrice": "购买价格", "SellPrice": "出售价格",
    "Custom_0": "自定义_0", "Custom_1": "自定义_1",
    "Custom_2": "自定义_2", "Custom_3": "自定义_3",
}

# 不在属性编辑器中显示的属性
_SKIP_ATTRS = {"BuyPrice", "SellPrice"}


def tr_hero(name: str) -> str:
    return HERO_ZH.get(name, name)

def tr_type(name: str) -> str:
    return TYPE_ZH.get(name, name)

def tr_tag(name: str) -> str:
    return TAG_ZH.get(name, name)

def tr_ench(name: str) -> str:
    return ENCH_ZH.get(name, name)

def tr_size(name: str) -> str:
    return SIZE_ZH.get(name, name)

def tr_attr(name: str) -> str:
    return ATTR_ZH.get(name, name)


# ── 数据加载 (缓存) ──────────────────────────────────────────────────

@st.cache_resource
def load_db() -> CardDB:
    db = CardDB()
    db.load()
    return db


db = load_db()


# ── 常量 ─────────────────────────────────────────────────────────────

SIZE_SLOTS = {"Small": 1, "Medium": 2, "Large": 3}
MAX_BOARD_SLOTS = 10
LINEUPS_FILE = Path(__file__).parent / "data" / "lineups.json"

GRID_COLORS = [
    "#4e79a7", "#e15759", "#59a14f", "#f28e2b", "#76b7b2",
    "#edc949", "#af7aa1", "#ff9da7", "#9c755f", "#bab0ac",
]


# ── 辅助函数 ──────────────────────────────────────────────────────────

def display_name(card) -> str:
    """生成中英双语显示名称。"""
    if card.name_zh:
        return f"{card.name_zh} ({card.name})"
    return card.name


def _item_size(name: str) -> int:
    """获取物品占格数。"""
    card = db.get_by_name(name)
    return SIZE_SLOTS.get(card.size, 1) if card and card.size else 1


def _used_slots(items: list[dict]) -> int:
    return sum(_item_size(it["name"]) for it in items if it.get("name"))


def build_board_from_config(config: list[dict]) -> Board:
    """从 UI 配置构建 Board。"""
    items = []
    for i, cfg in enumerate(config):
        if not cfg.get("name"):
            continue
        card = db.get_by_name(cfg["name"])
        if not card:
            continue
        ench = cfg["enchantment"] if cfg.get("enchantment", "(None)") != "(None)" else None
        bi = BoardItem(card, tier=cfg.get("tier", "Gold"), position=i, enchantment=ench)
        # 应用用户自定义的属性覆盖
        for attr, val in cfg.get("overrides", {}).items():
            bi.set_base_attribute(attr, val)
        items.append(bi)
    return Board(items)


def run_simulation(config_a: list[dict], config_b: list[dict],
                   health: int, runs: int) -> CombatResult | dict:
    """运行模拟，单次返回 CombatResult，批量返回统计 dict。"""
    if runs == 1:
        board_a = build_board_from_config(config_a)
        board_b = build_board_from_config(config_b)
        engine = CombatEngine(verbose=False)
        return engine.simulate(board_a, board_b, health, health)
    else:
        wins = {"player_a": 0, "player_b": 0, "draw": 0}
        total_time = 0
        for _ in range(runs):
            board_a = build_board_from_config(config_a)
            board_b = build_board_from_config(config_b)
            engine = CombatEngine(verbose=False)
            result = engine.simulate(board_a, board_b, health, health)
            wins[result.winner] += 1
            total_time += result.time_ms
        return {
            "wins": wins,
            "runs": runs,
            "avg_time_ms": total_time / runs,
        }


def _load_lineups() -> dict:
    """从 JSON 文件加载保存的阵容。"""
    if LINEUPS_FILE.exists():
        try:
            return json.loads(LINEUPS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_lineups(data: dict) -> None:
    """保存阵容到 JSON 文件。"""
    LINEUPS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LINEUPS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ── 棋盘格子可视化 ───────────────────────────────────────────────────

def _render_grid(items: list[dict]) -> str:
    """渲染 10 格棋盘 HTML。"""
    cells = []
    for i, item in enumerate(items):
        card = db.get_by_name(item["name"])
        size = _item_size(item["name"])
        name_zh = card.name_zh if card and card.name_zh else item["name"]
        tier = item.get("tier", "Bronze")
        tier_zh = TIER_ZH.get(tier, tier)
        ench = item.get("enchantment", "(None)")
        ench_str = f" · {tr_ench(ench)}" if ench != "(None)" else ""
        color = GRID_COLORS[i % len(GRID_COLORS)]

        cells.append(
            f'<div style="grid-column:span {size};background:{color};color:white;'
            f'text-align:center;padding:8px 2px;font-size:13px;font-weight:600;'
            f'border-radius:5px;line-height:1.4;overflow:hidden;">'
            f'{name_zh}'
            f'<br><span style="font-size:10px;font-weight:400;opacity:0.85;">'
            f'{tier_zh}{ench_str}</span></div>'
        )

    remaining = MAX_BOARD_SLOTS - _used_slots(items)
    if remaining > 0:
        cells.append(
            f'<div style="grid-column:span {remaining};background:#f5f5f5;'
            f'text-align:center;padding:8px 2px;font-size:12px;color:#bbb;'
            f'border-radius:5px;border:2px dashed #ddd;">空余 {remaining} 格</div>'
        )

    return (
        f'<div style="display:grid;grid-template-columns:repeat(10,1fr);'
        f'gap:4px;margin:8px 0;">{"".join(cells)}</div>'
    )


# ── 棋盘编辑器组件 ────────────────────────────────────────────────────

def board_editor(label: str, kp: str, hero_filter: str) -> list[dict]:
    """渲染带格子可视化的棋盘编辑器。"""
    st.subheader(label)

    # 初始化状态
    if f"{kp}_items" not in st.session_state:
        st.session_state[f"{kp}_items"] = []

    items: list[dict] = st.session_state[f"{kp}_items"]
    used = _used_slots(items)
    remaining = MAX_BOARD_SLOTS - used

    # ── 格子可视化 ──
    if items:
        st.markdown(_render_grid(items), unsafe_allow_html=True)
    st.caption(f"已用 {used}/{MAX_BOARD_SLOTS} 格 · {len(items)} 件物品")

    # ── 物品列表（可移除任意位置，可上下移动，可编辑属性）──
    for i, item in enumerate(items):
        # 确保每个物品有唯一 ID（用于 widget key 稳定性）
        if "id" not in item:
            item["id"] = uuid.uuid4().hex[:8]

        card = db.get_by_name(item["name"])
        name_zh = display_name(card) if card else item["name"]
        size = _item_size(item["name"])
        tier_zh = TIER_ZH.get(item.get("tier", ""), "")
        ench = item.get("enchantment", "(None)")
        ench_str = f" · {tr_ench(ench)}" if ench != "(None)" else ""
        size_str = f"{tr_size(card.size) if card and card.size else '小'}{size}格"
        has_overrides = bool(item.get("overrides"))
        override_badge = " `已修改`" if has_overrides else ""

        cols = st.columns([5, 0.6, 0.6, 0.8])
        with cols[0]:
            st.markdown(
                f"**{i+1}.** {name_zh} &nbsp; "
                f"`{size_str}` `{tier_zh}{ench_str}`{override_badge}"
            )
        with cols[1]:
            if i > 0:
                if st.button("↑", key=f"{kp}_up_{i}"):
                    lst = st.session_state[f"{kp}_items"]
                    lst[i-1], lst[i] = lst[i], lst[i-1]
                    st.rerun()
        with cols[2]:
            if i < len(items) - 1:
                if st.button("↓", key=f"{kp}_down_{i}"):
                    lst = st.session_state[f"{kp}_items"]
                    lst[i], lst[i+1] = lst[i+1], lst[i]
                    st.rerun()
        with cols[3]:
            if st.button("移除", key=f"{kp}_rm_{i}"):
                st.session_state[f"{kp}_items"].pop(i)
                st.rerun()

        # ── 属性编辑器（可折叠）──
        if card:
            iid = item["id"]
            # 计算物品在当前品阶+附魔下的有效属性
            effective = dict(card.get_attributes(item.get("tier", "Bronze")))
            if ench != "(None)" and ench in card.enchantments:
                for k, v in card.enchantments[ench].attributes.items():
                    effective[k] = effective.get(k, 0) + v

            # 过滤掉非战斗属性
            combat_attrs = sorted(
                [(k, v) for k, v in effective.items() if k not in _SKIP_ATTRS],
                key=lambda x: x[0],
            )

            if combat_attrs:
                overrides = item.get("overrides", {})
                with st.expander("编辑属性", expanded=False):
                    new_overrides = {}
                    # 2列布局
                    for j in range(0, len(combat_attrs), 2):
                        ac = st.columns(2)
                        for col_idx in range(2):
                            if j + col_idx >= len(combat_attrs):
                                break
                            attr, base_val = combat_attrs[j + col_idx]
                            with ac[col_idx]:
                                current_val = overrides.get(attr, base_val)
                                label = tr_attr(attr)
                                step = 100 if attr == "CooldownMax" else 1
                                new_val = st.number_input(
                                    label,
                                    value=int(current_val),
                                    step=step,
                                    key=f"{kp}_ov_{iid}_{attr}",
                                    min_value=0,
                                )
                                if new_val != int(base_val):
                                    new_overrides[attr] = new_val
                    # 更新 overrides
                    item["overrides"] = new_overrides if new_overrides else {}
                    if not item["overrides"] and "overrides" in item:
                        del item["overrides"]

    # ── 添加物品 ──
    if remaining > 0:
        # 筛选能放下的物品
        if hero_filter == "All":
            pool = db.items()
        else:
            pool = [c for c in db.by_hero(hero_filter) if c.type == "Item"]

        seen = set()
        addable = []
        for c in sorted(pool, key=lambda x: x.name):
            if c.name in seen:
                continue
            size = SIZE_SLOTS.get(c.size, 1) if c.size else 1
            if size > remaining:
                continue
            seen.add(c.name)
            size_label = f"{tr_size(c.size)}{size}格" if c.size else "小1格"
            addable.append((f"{display_name(c)}  [{size_label}]", c.name))

        if addable:
            st.divider()
            c1, c2, c3 = st.columns([3, 1.5, 1.5])
            with c1:
                add_names = [a[0] for a in addable]
                add_idx = st.selectbox(
                    "添加物品", range(len(add_names)),
                    format_func=lambda i: add_names[i],
                    key=f"{kp}_add_sel", label_visibility="collapsed",
                )
            with c2:
                add_tier = st.selectbox(
                    "品阶", TIERS, index=2, key=f"{kp}_add_tier",
                    label_visibility="collapsed",
                    format_func=lambda t: TIER_ZH.get(t, t),
                )
            with c3:
                add_ench = st.selectbox(
                    "附魔", ENCHANTMENTS, key=f"{kp}_add_ench",
                    label_visibility="collapsed", format_func=tr_ench,
                )

            if st.button("＋ 添加到棋盘", key=f"{kp}_add_btn", use_container_width=True):
                st.session_state[f"{kp}_items"].append({
                    "id": uuid.uuid4().hex[:8],
                    "name": addable[add_idx][1],
                    "tier": add_tier,
                    "enchantment": add_ench,
                })
                st.rerun()
    else:
        st.info("棋盘已满 (10/10 格)")

    # ── 阵容管理 ──
    with st.expander("阵容管理"):
        # 保存
        sc1, sc2 = st.columns([3, 1])
        with sc1:
            save_name = st.text_input(
                "名称", key=f"{kp}_save_name",
                label_visibility="collapsed", placeholder="输入阵容名称...",
            )
        with sc2:
            if st.button("保存", key=f"{kp}_save_btn") and save_name and items:
                all_lineups = _load_lineups()
                all_lineups[save_name] = list(items)
                _save_lineups(all_lineups)
                st.success(f"已保存: {save_name}")

        # 加载
        all_lineups = _load_lineups()
        if all_lineups:
            lc1, lc2 = st.columns([3, 1])
            with lc1:
                load_name = st.selectbox(
                    "加载", list(all_lineups.keys()),
                    key=f"{kp}_load_sel", label_visibility="collapsed",
                )
            with lc2:
                if st.button("加载", key=f"{kp}_load_btn"):
                    st.session_state[f"{kp}_items"] = list(all_lineups[load_name])
                    st.rerun()

        # 清空
        if items:
            if st.button("清空棋盘", key=f"{kp}_clear"):
                st.session_state[f"{kp}_items"] = []
                st.rerun()

    return items


# ══════════════════════════════════════════════════════════════════════
# 页面布局
# ══════════════════════════════════════════════════════════════════════

tab_sim, tab_db, tab_replay = st.tabs(["战斗模拟", "卡牌数据库", "战斗回放"])

# ── Tab 1: 战斗模拟器 ─────────────────────────────────────────────────

with tab_sim:
    st.title("战斗模拟器")

    # 侧边栏: 全局设置
    with st.sidebar:
        st.header("设置")
        hero_options = ["All"] + db.heroes()
        hero_filter = st.selectbox(
            "英雄筛选", hero_options,
            format_func=lambda h: "全部" if h == "All" else tr_hero(h),
        )
        health = st.slider("初始血量", 100, 3000, 800, 50)
        runs = st.number_input("模拟次数", 1, 10000, 1)

    # 两列: 双方棋盘
    col_a, col_b = st.columns(2)
    with col_a:
        config_a = board_editor("玩家 A", "pa", hero_filter)
    with col_b:
        config_b = board_editor("玩家 B", "pb", hero_filter)

    # 模拟按钮
    if st.button("开始模拟", type="primary", use_container_width=True):
        with st.spinner("模拟中..."):
            result = run_simulation(config_a, config_b, health, runs)

        if isinstance(result, CombatResult):
            # 单次结果
            st.session_state["last_result"] = result

            winner_map = {"player_a": "玩家 A", "player_b": "玩家 B", "draw": "平局"}
            winner = winner_map[result.winner]

            col1, col2, col3 = st.columns(3)
            col1.metric("胜者", winner)
            col2.metric("玩家 A 血量", f"{result.player_a_hp}/{health}")
            col3.metric("玩家 B 血量", f"{result.player_b_hp}/{health}")
            st.caption(f"战斗时长: {result.time_ms/1000:.1f}s")

            with st.expander("战斗日志", expanded=False):
                st.code("\n".join(result.log), language=None)
        else:
            # 批量结果
            st.session_state.pop("last_result", None)
            wins = result["wins"]

            col1, col2, col3 = st.columns(3)
            col1.metric("玩家 A 胜率", f"{wins['player_a']/result['runs']*100:.1f}%")
            col2.metric("玩家 B 胜率", f"{wins['player_b']/result['runs']*100:.1f}%")
            col3.metric("平局率", f"{wins['draw']/result['runs']*100:.1f}%")
            st.caption(f"平均时长: {result['avg_time_ms']/1000:.1f}s | 共 {result['runs']} 局")

            # 胜率饼图
            fig = go.Figure(data=[go.Pie(
                labels=["玩家 A", "玩家 B", "平局"],
                values=[wins["player_a"], wins["player_b"], wins["draw"]],
                marker_colors=["#4e79a7", "#e15759", "#bab0ac"],
            )])
            fig.update_layout(height=300, margin=dict(t=20, b=20))
            st.plotly_chart(fig, use_container_width=True)


# ── Tab 2: 卡牌数据库 ─────────────────────────────────────────────────

with tab_db:
    st.title("卡牌数据库")

    # 筛选器
    fc1, fc2, fc3 = st.columns(3)
    with fc1:
        db_search = st.text_input("搜索 (中/英文)", placeholder="火枪 / Musket")
    with fc2:
        db_hero_options = ["All"] + db.heroes()
        db_hero = st.selectbox(
            "英雄筛选", db_hero_options, key="db_hero",
            format_func=lambda h: "全部" if h == "All" else tr_hero(h),
        )
    with fc3:
        db_type_options = ["All", "Item", "Skill", "CombatEncounter"]
        db_type = st.selectbox(
            "卡牌类型", db_type_options, key="db_type",
            format_func=lambda t: "全部" if t == "All" else tr_type(t),
        )

    # 查询
    if db_search:
        cards = db.search(db_search)
    elif db_hero != "All":
        cards = db.by_hero(db_hero)
    else:
        cards = db.all_cards()

    if db_type != "All":
        cards = [c for c in cards if c.type == db_type]

    # 列表
    st.caption(f"共 {len(cards)} 张卡牌")
    card_names = [f"{display_name(c)} [{tr_type(c.type)}, {tr_size(c.size) if c.size else '-'}]" for c in cards[:200]]

    if card_names:
        selected_idx = st.selectbox(
            "选择卡牌查看详情",
            range(len(card_names)),
            format_func=lambda i: card_names[i],
        )

        card = cards[selected_idx]
        st.divider()
        if card.name_zh:
            st.subheader(f"{card.name_zh} ({card.name})")
        else:
            st.subheader(card.name)

        ic1, ic2 = st.columns(2)
        with ic1:
            st.markdown(f"**类型:** {tr_type(card.type)}")
            st.markdown(f"**尺寸:** {tr_size(card.size) if card.size else '无'}")
            heroes_str = ', '.join(tr_hero(h) for h in card.heroes) if card.heroes else '通用'
            st.markdown(f"**英雄:** {heroes_str}")
            tags_str = ', '.join(tr_tag(t) for t in card.tags) if card.tags else '无'
            st.markdown(f"**标签:** {tags_str}")

        with ic2:
            st.markdown("**基础属性:**")
            for attr, val in sorted(card.base_attributes.items()):
                st.text(f"  {tr_attr(attr)}: {val}")

        # 品阶属性对比
        if card.tiers:
            st.markdown("**品阶数值:**")
            tier_data = {}
            for tier_name in TIERS:
                td = card.tiers.get(tier_name)
                if td and td.override_attributes:
                    tier_data[tier_name] = td.override_attributes

            if tier_data:
                # 收集所有属性名
                all_attrs = set()
                for overrides in tier_data.values():
                    all_attrs.update(overrides.keys())

                rows = []
                for attr in sorted(all_attrs):
                    row = {"属性": tr_attr(attr)}
                    base = card.base_attributes.get(attr, "-")
                    row["基础"] = base
                    for tier_name in TIERS:
                        val = tier_data.get(tier_name, {}).get(attr)
                        row[TIER_ZH.get(tier_name, tier_name)] = val if val is not None else ""
                    rows.append(row)

                st.dataframe(rows, use_container_width=True, hide_index=True)

        # 能力
        if card.abilities:
            st.markdown("**能力:**")
            for aid, ab in card.abilities.items():
                trigger_type = ab.trigger.get("$type", "?") if ab.trigger else "?"
                action_type = ab.action.get("$type", "?") if ab.action else "?"
                st.text(f"  [{aid}] {trigger_type} -> {action_type} (priority={ab.priority})")

        # 附魔
        if card.enchantments:
            ench_names = [tr_ench(e) for e in card.enchantments.keys()]
            st.markdown("**可用附魔:** " + ", ".join(ench_names))


# ── Tab 3: 战斗回放 ───────────────────────────────────────────────────

with tab_replay:
    st.title("战斗回放")

    result = st.session_state.get("last_result")
    if not result or not isinstance(result, CombatResult):
        st.info("先运行一次单局模拟（模拟次数 = 1）才能查看回放。")
    elif not result.snapshots:
        st.warning("没有快照数据可用。")
    else:
        snapshots = result.snapshots

        # HP + Shield 曲线
        times = [s.time_ms / 1000 for s in snapshots]
        fig = make_subplots(
            rows=2, cols=1, shared_xaxes=True,
            subplot_titles=("血量 & 护盾", "灼烧 & 剧毒"),
            vertical_spacing=0.12,
        )

        # HP
        fig.add_trace(go.Scatter(
            x=times, y=[s.a_hp for s in snapshots],
            name="A 血量", line=dict(color="#4e79a7", width=2),
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=times, y=[s.b_hp for s in snapshots],
            name="B 血量", line=dict(color="#e15759", width=2),
        ), row=1, col=1)

        # Shield
        fig.add_trace(go.Scatter(
            x=times, y=[s.a_shield for s in snapshots],
            name="A 护盾", line=dict(color="#4e79a7", width=1, dash="dot"),
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=times, y=[s.b_shield for s in snapshots],
            name="B 护盾", line=dict(color="#e15759", width=1, dash="dot"),
        ), row=1, col=1)

        # Burn
        fig.add_trace(go.Scatter(
            x=times, y=[s.a_burn for s in snapshots],
            name="A 灼烧", fill="tozeroy",
            line=dict(color="#f28e2b", width=1),
        ), row=2, col=1)
        fig.add_trace(go.Scatter(
            x=times, y=[s.b_burn for s in snapshots],
            name="B 灼烧", fill="tozeroy",
            line=dict(color="#ff9da7", width=1),
        ), row=2, col=1)

        # Poison
        fig.add_trace(go.Scatter(
            x=times, y=[s.a_poison for s in snapshots],
            name="A 剧毒", line=dict(color="#59a14f", width=1, dash="dash"),
        ), row=2, col=1)
        fig.add_trace(go.Scatter(
            x=times, y=[s.b_poison for s in snapshots],
            name="B 剧毒", line=dict(color="#76b7b2", width=1, dash="dash"),
        ), row=2, col=1)

        fig.update_xaxes(title_text="时间（秒）", row=2, col=1)
        fig.update_yaxes(title_text="血量 / 护盾", row=1, col=1)
        fig.update_yaxes(title_text="叠加层数", row=2, col=1)
        fig.update_layout(height=500, margin=dict(t=40, b=20))
        st.plotly_chart(fig, use_container_width=True)

        # 时间轴滑块
        max_time = snapshots[-1].time_ms
        selected_ms = st.slider(
            "时间轴（毫秒）", 0, max_time, max_time,
            step=100, format="%d毫秒",
        )

        # 找到对应快照
        snap = next((s for s in reversed(snapshots) if s.time_ms <= selected_ms), snapshots[0])

        sc1, sc2 = st.columns(2)
        with sc1:
            st.metric("玩家 A 血量", f"{snap.a_hp}", delta=None)
            st.metric("玩家 A 护盾", f"{snap.a_shield}")
        with sc2:
            st.metric("玩家 B 血量", f"{snap.b_hp}", delta=None)
            st.metric("玩家 B 护盾", f"{snap.b_shield}")

        # 该时间点的事件
        if snap.events:
            st.markdown(f"**事件 @ {snap.time_ms}毫秒:**")
            for e in snap.events:
                st.text(e)

        # 完整战斗日志
        with st.expander("完整战斗日志", expanded=False):
            st.code("\n".join(result.log), language=None)
