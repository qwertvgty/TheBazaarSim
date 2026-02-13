"""bazaardb.gg 数据抓取模块。

通过 Next.js Server Actions 获取 The Bazaar 全量卡牌数据。
包含两个 Server Action：
  - search: 分页列表，每页 10 张卡牌（轻量，无 abilities/auras）
  - getCard: 单卡完整数据（含 abilities, auras, enchantments）
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://bazaardb.gg/"
CARDS_PER_PAGE = 10

# Server Action IDs（与 bazaardb.gg 部署版本绑定，可能变更）
DEFAULT_SEARCH_ACTION_ID = "40ef127d20df8faf4bef1c615162215e3d9d6288fd"
DEFAULT_GET_CARD_ACTION_ID = "6018751526b80c61aaad8f84289f50e87297dc514f"


class BazaarScraper:
    """bazaardb.gg 数据抓取器。"""

    def __init__(
        self,
        search_action_id: str = DEFAULT_SEARCH_ACTION_ID,
        get_card_action_id: str = DEFAULT_GET_CARD_ACTION_ID,
        delay: float = 0.3,
    ):
        self.search_action_id = search_action_id
        self.get_card_action_id = get_card_action_id
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        })

    def _post_server_action(self, action_id: str, payload: list) -> dict | None:
        """发送 Server Action POST 请求并解析 RSC flight 响应。"""
        headers = {
            "Accept": "text/x-component",
            "Next-Action": action_id,
            "Content-Type": "text/plain;charset=UTF-8",
        }
        resp = self.session.post(BASE_URL, headers=headers, data=json.dumps(payload))
        resp.raise_for_status()

        # RSC flight 格式：每行 "index:json_data"
        for line in resp.text.strip().split("\n"):
            if line.startswith("1:"):
                return json.loads(line[2:])
        return None

    def search(self, page: int = 0, category: str = "All", type_filter: list[str] | None = None) -> dict | None:
        """调用 search Server Action，返回分页结果。

        返回:
            {
                "pageCards": [...],
                "total": int,
                "explicitEnchantments": [...],
                ...
            }
        """
        params = {
            "query": "",
            "category": category,
            "type": type_filter or [],
            "sortBy": "Auto",
            "order": "ascending",
            "page": page,
            "showUnobtainable": False,
        }
        return self._post_server_action(self.search_action_id, [params])

    def get_card(self, name_or_id: str) -> dict | None:
        """调用 getCard Server Action，获取完整卡牌数据。"""
        return self._post_server_action(self.get_card_action_id, [name_or_id])

    def fetch_all_card_names(self) -> list[dict]:
        """分页获取全部卡牌的轻量数据（不含 abilities/auras）。"""
        all_cards = []
        page = 0

        # 首次请求获取总数
        result = self.search(page=0)
        if not result:
            logger.error("首次 search 请求失败")
            return []

        total = result.get("total", 0)
        all_cards.extend(result.get("pageCards", []))
        logger.info(f"总计 {total} 张卡牌，开始分页抓取...")

        total_pages = (total + CARDS_PER_PAGE - 1) // CARDS_PER_PAGE

        for page in range(1, total_pages):
            time.sleep(self.delay)
            result = self.search(page=page)
            if not result:
                logger.warning(f"第 {page} 页请求失败，跳过")
                continue

            cards = result.get("pageCards", [])
            if not cards:
                logger.info(f"第 {page} 页无数据，提前结束")
                break

            all_cards.extend(cards)
            if page % 20 == 0:
                logger.info(f"  进度: {len(all_cards)}/{total} ({len(all_cards)*100//total}%)")

        logger.info(f"轻量数据抓取完成: {len(all_cards)} 张卡牌")
        return all_cards

    def fetch_all_cards_full(self, card_ids: list[str] | None = None) -> list[dict]:
        """获取全部卡牌的完整数据（含 abilities/auras）。

        使用 UUID 查询以确保可靠匹配。

        Args:
            card_ids: 卡牌 UUID 列表。如为 None 则先调用 fetch_all_card_names 获取。
        """
        if card_ids is None:
            light_cards = self.fetch_all_card_names()
            card_ids = [c["Id"] for c in light_cards if "Id" in c]

        full_cards = []
        total = len(card_ids)
        failed = []

        for i, card_id in enumerate(card_ids):
            time.sleep(self.delay)
            try:
                card = self.get_card(card_id)
                if isinstance(card, dict) and "Id" in card:
                    full_cards.append(card)
                else:
                    failed.append(card_id)
                    logger.warning(f"获取 {card_id} 失败: 无效响应")
            except Exception as e:
                failed.append(card_id)
                logger.warning(f"获取 {card_id} 异常: {e}")

            if (i + 1) % 50 == 0:
                logger.info(f"  进度: {i+1}/{total} ({(i+1)*100//total}%)")

        logger.info(f"完整数据抓取完成: {len(full_cards)}/{total}，失败 {len(failed)} 张")
        if failed:
            logger.info(f"失败列表: {failed[:20]}{'...' if len(failed) > 20 else ''}")

        return full_cards

    @staticmethod
    def discover_action_ids() -> dict[str, str]:
        """尝试从 bazaardb.gg 的 JS chunks 中发现当前的 Server Action IDs。

        返回:
            {"search": "action_id", "getCard": "action_id"}
        """
        resp = requests.get(BASE_URL, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        })
        resp.raise_for_status()

        # 提取 JS chunk URLs
        chunk_urls = re.findall(r'src="(/_next/static/chunks/[^"]+)"', resp.text)
        action_ids = {}

        for chunk_url in chunk_urls:
            try:
                js_resp = requests.get(f"https://bazaardb.gg{chunk_url}", timeout=10)
                text = js_resp.text

                # 查找 createServerReference 调用
                for match in re.finditer(r'createServerReference\("([^"]+)"[^)]*"(search|getCard)"', text):
                    action_id, func_name = match.groups()
                    action_ids[func_name] = action_id
                    logger.info(f"发现 {func_name} action ID: {action_id}")

                if len(action_ids) == 2:
                    break
            except Exception:
                continue

        return action_ids
