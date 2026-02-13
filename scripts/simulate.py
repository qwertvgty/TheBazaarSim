"""战斗模拟器 CLI。

用法:
    python scripts/simulate.py --p1 "Knife Sharpener,Switchblade" --p2 "Vampire Squid,Massive Cleaver"
    python scripts/simulate.py --p1 "Knife Sharpener:Gold" --p2 "Vampire Squid" --runs 1000
    python scripts/simulate.py --p1 "Knife Sharpener:Gold:Turbo" --p2 "Vampire Squid" --verbose

物品格式: "名称" 或 "名称:品阶" 或 "名称:品阶:附魔"
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bazaar.db import CardDB
from bazaar.engine.board import Board, BoardItem
from bazaar.engine.combat import CombatEngine


def parse_item_spec(spec: str) -> tuple[str, str | None, str | None]:
    """解析物品规格字符串。返回 (名称, 品阶, 附魔)。"""
    parts = spec.strip().split(":")
    name = parts[0].strip()
    tier = parts[1].strip() if len(parts) > 1 else None
    enchantment = parts[2].strip() if len(parts) > 2 else None
    return name, tier, enchantment


def build_board(item_specs: str, db: CardDB) -> Board:
    """从逗号分隔的物品规格字符串构建 Board。"""
    items = []
    for i, spec in enumerate(item_specs.split(",")):
        name, tier, enchantment = parse_item_spec(spec)
        card = db.get_by_name(name)
        if card is None:
            # 尝试模糊搜索
            results = db.search(name)
            if results:
                print(f"未找到 '{name}'，使用最接近的: '{results[0].name}'")
                card = results[0]
            else:
                print(f"错误: 未找到卡牌 '{name}'")
                sys.exit(1)

        if card.type != "Item":
            print(f"警告: '{card.name}' 不是物品类型 (是 {card.type})，跳过")
            continue

        board_item = BoardItem(card, tier=tier, position=i, enchantment=enchantment)
        items.append(board_item)

    return Board(items)


def run_single(engine: CombatEngine, board_a: Board, board_b: Board, health: int, verbose: bool) -> None:
    """运行单场模拟。"""
    result = engine.simulate(board_a, board_b, health, health)

    print(f"\n{'='*60}")
    print(f"  战斗结果: {result.winner.upper()}")
    print(f"{'='*60}")
    print(f"  持续: {result.time_ms}ms ({result.time_ms/1000:.1f}s)")
    print(f"  Player A HP: {result.player_a_hp}")
    print(f"  Player B HP: {result.player_b_hp}")

    if verbose:
        print(f"\n--- 战斗日志 ---")
        for line in result.log:
            print(f"  {line}")


def run_monte_carlo(
    db: CardDB,
    specs_a: str,
    specs_b: str,
    health: int,
    runs: int,
) -> None:
    """运行 Monte Carlo 模拟。"""
    wins = {"player_a": 0, "player_b": 0, "draw": 0}
    total_time = 0

    for i in range(runs):
        # 每次重新构建 Board（重置运行时状态）
        board_a = build_board(specs_a, db)
        board_b = build_board(specs_b, db)
        engine = CombatEngine(verbose=False)
        result = engine.simulate(board_a, board_b, health, health)
        wins[result.winner] += 1
        total_time += result.time_ms

    print(f"\n{'='*60}")
    print(f"  Monte Carlo 模拟结果 ({runs} 场)")
    print(f"{'='*60}")
    print(f"  Player A 胜率: {wins['player_a']/runs*100:.1f}% ({wins['player_a']}/{runs})")
    print(f"  Player B 胜率: {wins['player_b']/runs*100:.1f}% ({wins['player_b']}/{runs})")
    print(f"  平局率:        {wins['draw']/runs*100:.1f}% ({wins['draw']}/{runs})")
    print(f"  平均战斗时长:  {total_time/runs:.0f}ms ({total_time/runs/1000:.1f}s)")


def main():
    parser = argparse.ArgumentParser(description="The Bazaar 战斗模拟器")
    parser.add_argument("--p1", required=True, help="Player A 物品列表 (逗号分隔)")
    parser.add_argument("--p2", required=True, help="Player B 物品列表 (逗号分隔)")
    parser.add_argument("--health", type=int, default=800, help="初始血量 (默认 800)")
    parser.add_argument("--runs", type=int, default=1, help="模拟次数 (>1 为 Monte Carlo)")
    parser.add_argument("--verbose", "-v", action="store_true", help="输出详细战斗日志")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(message)s",
    )

    db = CardDB()
    n = db.load()
    if n == 0:
        print("数据库为空，请先运行: python scripts/scrape_cards.py --full")
        sys.exit(1)

    print(f"已加载 {n} 张卡牌")

    # 显示阵容
    print(f"\nPlayer A: {args.p1}")
    print(f"Player B: {args.p2}")

    if args.runs > 1:
        run_monte_carlo(db, args.p1, args.p2, args.health, args.runs)
    else:
        board_a = build_board(args.p1, db)
        board_b = build_board(args.p2, db)

        print(f"\nA Board: {[f'{i.name}({i.tier})' for i in board_a.items]}")
        print(f"B Board: {[f'{i.name}({i.tier})' for i in board_b.items]}")

        engine = CombatEngine(verbose=args.verbose)
        run_single(engine, board_a, board_b, args.health, args.verbose)


if __name__ == "__main__":
    main()
