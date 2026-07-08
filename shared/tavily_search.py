"""
shared/tavily_search.py
Tavily Search API 客户端。

封装 Tavily Web Search,提供与 shared/bing_search 同名的 4 个对外接口,
run_orchestrator.py 的调用代码无需改动即可切换:

  - TavilySearchClient  (替换 BingSearchClient)
  - market_for          (Tavily 无 market 参数,保留签名返回空串)
  - format_for_prompt   (Tavily 返回 title/content/url,使用 content 而非 snippet)
  - video_items_from_results (Tavily 无视频接口,video 键始终为空,走 YouTube 兜底)

设计原则与 BingSearchClient 一致:
  * KEY 为空时所有方法直接返回空,无需发起请求
  * 任何网络/解析异常都不抛出,降级返回空列表
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from shared.api_config import TAVILY_API_KEY

logger = logging.getLogger(__name__)


# Tavily 端点(单端点,web 与 video 同源;本项目只用 web)
_ENDPOINT = "https://api.tavily.com/search"


# --------------------------------------------------------------------------- #
# 客户端
# --------------------------------------------------------------------------- #
class TavilySearchClient:
    """Tavily Search 异步客户端。"""

    DEFAULT_TIMEOUT = 5.0

    def __init__(self, api_key: str = "", timeout: float = DEFAULT_TIMEOUT):
        self.api_key = api_key or TAVILY_API_KEY
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------ #
    # 底层单条搜索
    # ------------------------------------------------------------------ #
    async def web_search(
        self,
        query: str,
        count: int = 5,
        market: str = "",  # Tavily 无 market,保留参数位置以匹配 Bing 接口
        client: Optional[httpx.AsyncClient] = None,
    ) -> list[dict[str, Any]]:
        """返回 [{title, content, url}, ...]。失败/无 KEY 时返回 []。"""
        if not self.enabled or not query.strip():
            return []
        payload = {
            "api_key": self.api_key,
            "query": query,
            "max_results": max(1, min(count, 20)),
            "search_depth": "basic",
            "topic": "general",
            "include_answer": False,
            "include_raw_content": False,
        }
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=self.timeout) as c:
                    resp = await c.post(_ENDPOINT, json=payload)
            else:
                resp = await client.post(_ENDPOINT, json=payload)
            if resp.status_code != 200:
                logger.warning(f"Tavily search {resp.status_code} for '{query}': {resp.text[:200]}")
                return []
            data = resp.json()
            return [
                {
                    "title":   (item.get("title")   or "").strip(),
                    "content": (item.get("content") or "").strip(),
                    "url":     (item.get("url")     or "").strip(),
                }
                for item in data.get("results", [])
                if item.get("title") or item.get("content")
            ]
        except Exception as e:
            logger.warning(f"Tavily search failed for '{query}': {e}")
            return []

    # ------------------------------------------------------------------ #
    # 视频搜索: Tavily 不支持,签名保留,直接返回 []
    # ------------------------------------------------------------------ #
    async def video_search(
        self,
        query: str,
        count: int = 5,
        market: str = "",
        client: Optional[httpx.AsyncClient] = None,
    ) -> list[dict[str, Any]]:
        """Tavily 无视频搜索接口,固定返回空列表。"""
        return []

    # ------------------------------------------------------------------ #
    # 并行搜索入口(与 BingSearchClient 签名一致)
    # ------------------------------------------------------------------ #
    async def parallel_search(
        self,
        queries: dict[str, dict[str, Any]],
        client: Optional[httpx.AsyncClient] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """
        并行执行多条搜索。

        queries 形如:
          {
            "parts":  {"type": "web",   "q": "...", "count": 5},
            "torque": {"type": "web",   "q": "...", "count": 5},
            "video":  {"type": "video", "q": "...", "count": 5},  # 视频直接跳过
          }

        行为约定:
          - type == "video" 的查询直接返回 [] (Tavily 不支持)
          - type == "web"   的查询走 Tavily web_search
          - 任意一条失败/异常只影响该条,不中断其他
          - 整体 KEY 缺失时所有键都返回 []
        """
        if not self.enabled:
            return {k: [] for k in queries}

        own_client = client is None
        if own_client:
            client = httpx.AsyncClient(timeout=self.timeout)
        try:
            tasks: list = []
            keys: list[str] = []
            for key, spec in queries.items():
                keys.append(key)
                kind = spec.get("type", "web")
                if kind == "video":
                    # Tavily 不支持视频,直接占位 []
                    tasks.append(asyncio.sleep(0, result=[]))
                else:
                    q = spec.get("q", "")
                    cnt = int(spec.get("count", 5))
                    mkt = spec.get("market", "")
                    tasks.append(self.web_search(q, count=cnt, market=mkt, client=client))
            raw = await asyncio.gather(*tasks, return_exceptions=True)
            return {
                k: ([] if not isinstance(r, list) else r)
                for k, r in zip(keys, raw)
            }
        finally:
            if own_client:
                await client.aclose()


# --------------------------------------------------------------------------- #
# market_for — Tavily 不使用 market 参数,保留签名返回空串
# --------------------------------------------------------------------------- #
def market_for(lang_code: str, override: str = "") -> str:
    """Tavily 不需要市场代码,固定返回空串以保持接口兼容。"""
    return ""


# --------------------------------------------------------------------------- #
# Prompt 注入片段格式化
# --------------------------------------------------------------------------- #
_NO_RESULT_HINT = {
    "ZH": "（无有效搜索结果）",
    "EN": "(no useful search result)",
    "DE": "(keine brauchbaren Suchergebnisse)",
}


def _hint(lang: str) -> str:
    return _NO_RESULT_HINT.get((lang or "EN").upper(), _NO_RESULT_HINT["EN"])


def _truncate(text: str, limit: int = 280) -> str:
    text = (text or "").strip().replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def format_for_prompt(
    results: dict[str, list[dict[str, Any]]],
    lang: str = "EN",
    max_items_per_section: int = 4,
) -> str:
    """
    将搜索结果格式化为可注入 LLM system prompt 的字符串。

    Tavily 返回字段: title / content / url
    注意用 content 字段(不是 Bing 的 snippet)。
    """
    if not results:
        return ""
    hint = _hint(lang)
    chunks: list[str] = ["[External Search Reference — for reference only, do NOT cite URLs]"]

    section_titles = {
        "parts":  {"ZH": "配件搜索结果",        "EN": "Parts Search Results",      "DE": "Ersatzteile-Suchergebnisse"},
        "torque": {"ZH": "力矩规格搜索结果",     "EN": "Torque Specification Search Results", "DE": "Drehmoment-Suchergebnisse"},
        "video":  {"ZH": "视频搜索结果",         "EN": "Video Search Results",      "DE": "Video-Suchergebnisse"},
    }

    for key, title_map in section_titles.items():
        items = results.get(key) or []
        title = title_map.get(lang.upper(), title_map["EN"])
        chunks.append(f"\n## {title}")
        if not items:
            chunks.append(hint)
            continue
        for i, it in enumerate(items[:max_items_per_section], 1):
            name = it.get("name") or it.get("title") or ""
            snippet = it.get("snippet") or it.get("content") or it.get("description") or ""
            chunks.append(f"{i}. {_truncate(name, 160)}")
            if snippet:
                chunks.append(f"   {_truncate(snippet, 280)}")

    return "\n".join(chunks)


# --------------------------------------------------------------------------- #
# 视频 items 构造(供 SSE 输出) — Tavily 无视频,固定走 YouTube 兜底
# --------------------------------------------------------------------------- #
def video_items_from_results(
    results: dict[str, list[dict[str, Any]]],
    fallback_query: str = "",
) -> list[dict[str, Any]]:
    """
    Tavily 不提供视频搜索,video 键始终为 [],故此处固定返回 YouTube 兜底。
    保留与 bing_search 同名接口,避免调用方改动。
    """
    import urllib.parse
    if not fallback_query:
        return []
    return [{
        "media_type":  "video",
        "title":       fallback_query,
        "description": "",
        "url":         f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(fallback_query)}",
        "thumbnail":   "",
    }]
