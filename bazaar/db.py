"""本地数据存储与查询模块。

管理卡牌数据的加载、存储与查询，作为模拟器的数据访问层。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterator

from .models import Card

logger = logging.getLogger(__name__)

DEFAULT_DATA_DIR = Path(__file__).parent.parent / "data"


class CardDB:
    """卡牌数据库。"""

    def __init__(self, data_dir: Path | str = DEFAULT_DATA_DIR):
        self.data_dir = Path(data_dir)
        self._cards: dict[str, Card] = {}         # id -> Card
        self._by_name: dict[str, Card] = {}        # name (lowercase) -> Card
        self._by_name_zh: dict[str, Card] = {}     # name_zh -> Card
        self._by_type: dict[str, list[Card]] = {}  # type -> [Card]
        self._by_hero: dict[str, list[Card]] = {}  # hero -> [Card]
        self._by_tag: dict[str, list[Card]] = {}   # tag -> [Card]

    @property
    def raw_file(self) -> Path:
        return self.data_dir / "raw" / "cards_full.json"

    def save_raw(self, cards: list[dict]) -> None:
        """保存原始 JSON 数据。"""
        self.raw_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.raw_file, "w", encoding="utf-8") as f:
            json.dump(cards, f, ensure_ascii=False, indent=2)
        logger.info(f"已保存 {len(cards)} 张原始卡牌数据到 {self.raw_file}")

    def load(self, file_path: Path | str | None = None) -> int:
        """从 JSON 文件加载卡牌数据。"""
        path = Path(file_path) if file_path else self.raw_file
        if not path.exists():
            logger.error(f"数据文件不存在: {path}")
            return 0

        with open(path, "r", encoding="utf-8") as f:
            raw_cards = json.load(f)

        self._cards.clear()
        self._by_name.clear()
        self._by_name_zh.clear()
        self._by_type.clear()
        self._by_hero.clear()
        self._by_tag.clear()

        for raw in raw_cards:
            try:
                card = Card.from_raw(raw)
                self._cards[card.id] = card
                self._by_name[card.name.lower()] = card
                if card.name_zh:
                    self._by_name_zh[card.name_zh] = card

                self._by_type.setdefault(card.type, []).append(card)
                for hero in card.heroes:
                    self._by_hero.setdefault(hero, []).append(card)
                for tag in card.tags:
                    self._by_tag.setdefault(tag, []).append(card)
            except Exception as e:
                name = raw.get("Title", {}).get("Text", "unknown")
                logger.warning(f"解析卡牌 {name!r} 失败: {e}")

        logger.info(f"已加载 {len(self._cards)} 张卡牌")
        return len(self._cards)

    # ── 查询方法 ─────────────────────────────────────────────────────

    def get(self, card_id: str) -> Card | None:
        """按 ID 获取卡牌。"""
        return self._cards.get(card_id)

    def get_by_name(self, name: str) -> Card | None:
        """按名称获取卡牌（不区分大小写）。"""
        return self._by_name.get(name.lower())

    def get_by_name_zh(self, name_zh: str) -> Card | None:
        """按中文名获取卡牌。"""
        return self._by_name_zh.get(name_zh)

    def search(self, name: str) -> list[Card]:
        """按名称模糊搜索（同时搜索英文名和中文名）。"""
        name_lower = name.lower()
        return [c for c in self._cards.values()
                if name_lower in c.name.lower() or name in c.name_zh]

    def items(self) -> list[Card]:
        """获取全部物品。"""
        return self._by_type.get("Item", [])

    def skills(self) -> list[Card]:
        """获取全部技能。"""
        return self._by_type.get("Skill", [])

    def by_hero(self, hero: str) -> list[Card]:
        """按英雄筛选。"""
        return self._by_hero.get(hero, [])

    def by_tag(self, tag: str) -> list[Card]:
        """按标签筛选。"""
        return self._by_tag.get(tag, [])

    def by_tags(self, tags: list[str], match_all: bool = False) -> list[Card]:
        """按多个标签筛选。match_all=True 时要求全部匹配。"""
        if not tags:
            return list(self._cards.values())
        if match_all:
            sets = [set(c.id for c in self._by_tag.get(t, [])) for t in tags]
            common_ids = set.intersection(*sets) if sets else set()
            return [self._cards[cid] for cid in common_ids]
        else:
            seen = set()
            result = []
            for t in tags:
                for c in self._by_tag.get(t, []):
                    if c.id not in seen:
                        seen.add(c.id)
                        result.append(c)
            return result

    def all_cards(self) -> list[Card]:
        """获取全部卡牌。"""
        return list(self._cards.values())

    def heroes(self) -> list[str]:
        """获取全部英雄名称。"""
        return sorted(self._by_hero.keys())

    def all_tags(self) -> list[str]:
        """获取全部标签。"""
        return sorted(self._by_tag.keys())

    def stats(self) -> dict:
        """返回数据库统计信息。"""
        return {
            "total": len(self._cards),
            "types": {t: len(cards) for t, cards in sorted(self._by_type.items())},
            "heroes": {h: len(cards) for h, cards in sorted(self._by_hero.items())},
        }

    def __len__(self) -> int:
        return len(self._cards)

    def __iter__(self) -> Iterator[Card]:
        return iter(self._cards.values())

    def __repr__(self) -> str:
        return f"CardDB({len(self._cards)} cards)"
