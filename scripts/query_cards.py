"""卡牌数据查询工具。

用法:
    python scripts/query_cards.py                           # 显示数据库统计
    python scripts/query_cards.py search "sword"            # 按名称搜索
    python scripts/query_cards.py hero Vanessa              # 按英雄筛选物品
    python scripts/query_cards.py tag Weapon                # 按标签筛选
    python scripts/query_cards.py card "Knife Sharpener"    # 查看卡牌详情
    python scripts/query_cards.py triggers                  # 统计所有触发类型
    python scripts/query_cards.py actions                   # 统计所有动作类型
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bazaar.db import CardDB


def print_card_detail(card):
    """打印卡牌详细信息。"""
    print(f"\n{'='*60}")
    print(f"  {card.name}")
    print(f"{'='*60}")
    print(f"  类型: {card.type}  |  尺寸: {card.size} ({card.slot_size}格)  |  起始品阶: {card.base_tier}")
    print(f"  英雄: {', '.join(card.heroes) or '-'}")
    print(f"  标签: {', '.join(card.display_tags) or '-'}")
    if card.hidden_tags:
        print(f"  隐藏标签: {', '.join(card.hidden_tags)}")

    print(f"\n  -- 属性 --")
    for tier_name in ["Bronze", "Silver", "Gold", "Diamond", "Legendary"]:
        if tier_name in card.tiers or tier_name == card.base_tier:
            attrs = card.get_attributes(tier_name)
            if attrs:
                display = {k: v for k, v in attrs.items() if k not in ("SellPrice", "BuyPrice")}
                if display:
                    print(f"  [{tier_name:9s}] {display}")

    if card.tooltips:
        print(f"\n  -- 效果 --")
        for i, tip in enumerate(card.tooltips):
            content = tip.get("Content", {})
            text = content.get("Text", "") if isinstance(content, dict) else str(content)
            tip_type = tip.get("TooltipType", "")
            # 替换占位符为基础品阶的值
            for placeholder, values in card.tooltip_replacements.items():
                if card.base_tier in values:
                    text = text.replace(placeholder, str(values[card.base_tier]))
            print(f"  [{tip_type:7s}] {text}")

    if card.abilities:
        print(f"\n  -- 能力 ({len(card.abilities)}) --")
        for aid, ability in card.abilities.items():
            trigger_type = ability.trigger.get("$type", "?")
            action_type = ability.action.get("$type", "?")
            print(f"  [{aid}] {trigger_type} -> {action_type} (优先级: {ability.priority})")

    if card.enchantments:
        print(f"\n  -- 附魔 --")
        ench_names = list(card.enchantments.keys())
        print(f"  可用: {', '.join(ench_names)}")

    print()


def main():
    db = CardDB()
    n = db.load()
    if n == 0:
        print("数据库为空，请先运行: python scripts/scrape_cards.py")
        return

    if len(sys.argv) < 2:
        stats = db.stats()
        print(f"\n数据库统计:")
        print(f"  总计: {stats['total']} 张卡牌")
        print(f"\n  类型分布:")
        for t, count in stats["types"].items():
            print(f"    {t}: {count}")
        print(f"\n  英雄分布:")
        for h, count in stats["heroes"].items():
            print(f"    {h}: {count}")
        print(f"\n  全部标签: {', '.join(db.all_tags())}")
        return

    cmd = sys.argv[1]

    if cmd == "search" and len(sys.argv) > 2:
        query = " ".join(sys.argv[2:])
        results = db.search(query)
        print(f"\n搜索 '{query}': {len(results)} 个结果")
        for c in results[:30]:
            cd = f" cd={c.cooldown_ms}ms" if c.cooldown_ms else ""
            print(f"  [{c.type:5s}] {c.name:30s} {c.base_tier:8s} {c.size or '-':6s} {','.join(c.heroes):10s}{cd}")

    elif cmd == "hero" and len(sys.argv) > 2:
        hero = sys.argv[2]
        items = [c for c in db.by_hero(hero) if c.type == "Item"]
        skills = [c for c in db.by_hero(hero) if c.type == "Skill"]
        print(f"\n{hero}: {len(items)} 物品, {len(skills)} 技能")
        print(f"\n  -- 物品 --")
        for c in sorted(items, key=lambda x: x.name):
            cd = f" cd={c.cooldown_ms}ms" if c.cooldown_ms else ""
            tags = ", ".join(c.display_tags)
            print(f"  {c.name:30s} {c.base_tier:8s} {c.size or '-':6s} [{tags}]{cd}")

    elif cmd == "tag" and len(sys.argv) > 2:
        tag = sys.argv[2]
        cards = db.by_tag(tag)
        items = [c for c in cards if c.type == "Item"]
        print(f"\n标签 '{tag}': {len(cards)} 张卡牌 ({len(items)} 物品)")
        for c in items[:30]:
            print(f"  {c.name:30s} {c.base_tier:8s} {','.join(c.heroes):10s}")

    elif cmd == "card" and len(sys.argv) > 2:
        name = " ".join(sys.argv[2:])
        card = db.get_by_name(name)
        if card:
            print_card_detail(card)
        else:
            results = db.search(name)
            if results:
                print(f"未找到 '{name}'，你是否在找:")
                for c in results[:10]:
                    print(f"  - {c.name}")
            else:
                print(f"未找到 '{name}'")

    elif cmd == "triggers":
        trigger_counts = {}
        for c in db.all_cards():
            for ability in c.abilities.values():
                t = ability.trigger.get("$type", "unknown")
                trigger_counts[t] = trigger_counts.get(t, 0) + 1
        print(f"\n触发类型统计:")
        for t, count in sorted(trigger_counts.items(), key=lambda x: -x[1]):
            print(f"  {t:40s} {count}")

    elif cmd == "actions":
        action_counts = {}
        for c in db.all_cards():
            for ability in c.abilities.values():
                a = ability.action.get("$type", "unknown")
                action_counts[a] = action_counts.get(a, 0) + 1
        print(f"\n动作类型统计:")
        for a, count in sorted(action_counts.items(), key=lambda x: -x[1]):
            print(f"  {a:45s} {count}")

    else:
        print(__doc__)


if __name__ == "__main__":
    main()
