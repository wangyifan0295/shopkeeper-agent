"""
foxminer 外部接口客户端

供管理端「采集审核」链路在线增量拉取新对局使用，另暴露实时对局
快照方法供预测页「拉取实时名单」按钮调用。安全边界：
- 请求域名硬编码白名单（https://foxminer.icu/api/history 与
  https://foxminer.icu/api/live），不接受任何前端传入的 URL，杜绝 SSRF；
- 单请求 15 秒超时，响应体超过上限直接拒绝，防异常返回拖垮进程；
- 相邻请求间隔 0.15 秒频控，避免打满外部接口触发封禁。
采集只拉差集场次并保留原始昵称（名字归属交给审核台人工辨别），
build_name_index 仅用于标记同名多人 / 查无此人警告。
"""

import asyncio
import json
from typing import Any

import httpx

# 严格白名单：外部采集唯一允许的数据源
BASE_URL = "https://foxminer.icu/api/history"
# 实时对局快照（预测页拉取当前场次名单用），同属硬编码白名单
LIVE_BASE_URL = "https://foxminer.icu/api/live"
MODE = "万象大赛"
PAGE_SIZE = 100
REQUEST_INTERVAL_SECONDS = 0.15
REQUEST_TIMEOUT_SECONDS = 15
# 单响应体积上限：正常列表页 / 单场详情都在数百 KB 内，2MB 兜底防异常
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class FoxminerClientError(Exception):
    """外部接口请求失败或返回结构异常"""


class FoxminerClient:
    """foxminer 历史接口的异步只读客户端"""

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS),
            headers={"User-Agent": "shopkeeper-agent-admin/2.0"},
            follow_redirects=False,
        )
        self._last_request_at = 0.0

    async def close(self) -> None:
        await self._client.aclose()

    async def _get_json(
        self, path: str, params: dict | None = None, base: str = BASE_URL
    ) -> Any:
        """带频控与流式体积上限的 GET，返回解析后的 JSON

        base 只允许模块内硬编码的 BASE_URL / LIVE_BASE_URL 两个白名单值；
        传入绝对 URL 时 httpx 会忽略 client 上配置的 base_url。
        """
        # 频控：相邻请求至少间隔 0.15s，多协程并发时也共用这一个节流点
        wait = self._last_request_at + REQUEST_INTERVAL_SECONDS - asyncio.get_running_loop().time()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_request_at = asyncio.get_running_loop().time()

        try:
            # 流式读取并在累计超限时立即断开：等整个响应下载完再检查
            # 长度（len(response.content)）防不住超大响应拖垮内存
            chunks: list[bytes] = []
            received = 0
            async with self._client.stream(
                "GET", f"{base}/{path}", params=params or {}
            ) as response:
                if response.status_code != 200:
                    raise FoxminerClientError(
                        f"外部接口返回异常状态码 {response.status_code}"
                    )
                async for chunk in response.aiter_bytes():
                    received += len(chunk)
                    if received > MAX_RESPONSE_BYTES:
                        raise FoxminerClientError(
                            "外部接口响应体超过安全上限，已中止下载"
                        )
                    chunks.append(chunk)
            raw = b"".join(chunks)
        except httpx.HTTPError as exc:
            raise FoxminerClientError(f"外部接口请求失败：{exc}") from exc
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FoxminerClientError("外部接口返回非 JSON 内容") from exc

    async def _paged_get(self, path: str, extra: dict | None = None) -> list[dict]:
        """翻页拉全一个列表接口，返回合并后的 items"""
        items: list[dict] = []
        offset = 0
        while True:
            page = await self._get_json(
                path, {"limit": PAGE_SIZE, "offset": offset, **(extra or {})}
            )
            batch = page.get("items", []) if isinstance(page, dict) else []
            items.extend(batch)
            offset += len(batch)
            if not batch or offset >= (page.get("total", 0) if isinstance(page, dict) else 0):
                return items

    async def fetch_match_keys(self) -> list[dict]:
        """万象大赛模式的对局摘要列表（含 match_key，用于差集比对）"""
        return await self._paged_get("matches", {"mode": MODE})

    async def fetch_match_detail(self, match_key: str) -> dict:
        """单场对局详情（头信息 + 6 席位原始名单）"""
        payload = await self._get_json("match", {"key": match_key})
        if not isinstance(payload, dict) or "match" not in payload or "players" not in payload:
            raise FoxminerClientError(f"对局 {match_key} 详情结构不完整")
        return payload

    async def fetch_players(self) -> list[dict]:
        """万象大赛模式的选手 identity 目录（含曾用名，同名警告判定依据）"""
        return await self._paged_get("players", {"mode": MODE})

    async def fetch_live_current(self) -> dict:
        """当前场次实时快照（6 席名单 / 棋手 / 禁用阵营 / 采集状态）"""
        payload = await self._get_json("current", base=LIVE_BASE_URL)
        if not isinstance(payload, dict):
            raise FoxminerClientError("实时接口返回结构异常")
        return payload


def build_name_index(players: list[dict]) -> dict[str, list[dict]]:
    """名字 -> 使用过该名字（当前或曾用）的 identity 列表

    供采集侧只做归属核对：多归属的名字标「同名多人」警告、查无此人的
    标「无档案」警告，采集本身不改写任何名字。
    """
    index: dict[str, list[dict]] = {}
    for player in players:
        for name in [player["name"], *player.get("old_names", [])]:
            index.setdefault(name, []).append(player)
    return index
