"""抓取 bazaardb.gg 全部卡牌数据。

用法:
    python scripts/scrape_cards.py              # 抓取轻量数据（无 abilities）
    python scripts/scrape_cards.py --full        # 抓取完整数据（含 abilities/auras）
    python scripts/scrape_cards.py --full --discover  # 先自动发现最新的 Action IDs
"""

import argparse
import json
import logging
import sys
from pathlib import Path

# 将项目根目录加入 sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from bazaar.scraper import BazaarScraper
from bazaar.db import CardDB

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="抓取 bazaardb.gg 卡牌数据")
    parser.add_argument("--full", action="store_true", help="抓取完整数据（含 abilities/auras，约 8 分钟）")
    parser.add_argument("--discover", action="store_true", help="自动发现最新的 Server Action IDs")
    parser.add_argument("--delay", type=float, default=0.3, help="请求间隔秒数 (默认 0.3)")
    args = parser.parse_args()

    # 可选：自动发现 Action IDs
    kwargs = {}
    if args.discover:
        logger.info("正在自动发现 Server Action IDs...")
        action_ids = BazaarScraper.discover_action_ids()
        if "search" in action_ids:
            kwargs["search_action_id"] = action_ids["search"]
        if "getCard" in action_ids:
            kwargs["get_card_action_id"] = action_ids["getCard"]
        logger.info(f"发现的 Action IDs: {action_ids}")

    scraper = BazaarScraper(delay=args.delay, **kwargs)
    db = CardDB()

    if args.full:
        # 完整抓取：先获取名称列表，再逐个获取详情
        logger.info("开始完整数据抓取（含 abilities/auras）...")
        cards = scraper.fetch_all_cards_full()
    else:
        # 轻量抓取：仅分页获取基本信息
        logger.info("开始轻量数据抓取...")
        cards = scraper.fetch_all_card_names()

    if not cards:
        logger.error("未获取到任何数据！")
        sys.exit(1)

    # 保存原始数据
    db.save_raw(cards)

    # 验证：加载并输出统计信息
    db.load()
    stats = db.stats()
    logger.info(f"数据库统计:")
    logger.info(f"  总计: {stats['total']} 张卡牌")
    logger.info(f"  类型: {stats['types']}")
    logger.info(f"  英雄: {stats['heroes']}")

    # 示例查询
    logger.info("\n--- 示例查询 ---")
    for hero in db.heroes():
        hero_items = [c for c in db.by_hero(hero) if c.type == "Item"]
        logger.info(f"  {hero}: {len(hero_items)} 物品")


if __name__ == "__main__":
    main()
