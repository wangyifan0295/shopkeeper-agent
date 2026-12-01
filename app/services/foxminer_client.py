"""
foxminer 外部接口客户端

供管理端「采集审核」链路在线增量拉取新对局使用。安全边界：
- 请求域名硬编码白名单（https://foxminer.icu/api/history），不接受任何
  前端传入的 URL，杜绝 SSRF；
- 单请求 15 秒超时，响应体超过上限直接拒绝，防异常返回拖垮进程；
- 相邻请求间隔 0.15 秒频控，避免打满外部接口触发封禁。
数据消歧（identity 归一 / 同名档案对账）的纯逻辑与命令行脚本保持一致，
但按增量场景只对差集场次做档案对账，控制外部请求量。
"""

import asyncio
import json
from typing import Any

import httpx

from app.core.log import logger

# 严格白名单：外部采集唯一允许的数据源
BASE_URL = "https://foxminer.icu/api/history"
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

    async def _get_json(self, path: str, params: dict | None = None) -> Any:
        """带频控与流式体积上限的 GET，返回解析后的 JSON"""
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
                "GET", f"/{path}", params=params or {}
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
        """万象大赛模式的选手 identity 目录（含曾用名，消歧第一层依据）"""
        return await self._paged_get("players", {"mode": MODE})

    async def fetch_player_profile(self, name: str) -> dict:
        """单个选手档案（matches 列出其每场用名，供同名冲突逐场对账）"""
        profile = await self._get_json("player", {"name": name})
        return profile if isinstance(profile, dict) else {}


def build_name_index(players: list[dict]) -> dict[str, list[dict]]:
    """名字 -> 使用过该名字（当前或曾用）的 identity 列表

    与命令行脚本 fetch_foxminer_matches.build_name_index 保持同一语义：
    单归属的名字可直接归一到其当前名，多归属的是同名冲突需对账。
    """
    index: dict[str, list[dict]] = {}
    for player in players:
        for name in [player["name"], *player.get("old_names", [])]:
            index.setdefault(name, []).append(player)
    return index


async def resolve_conflicts_for_matches(
    client: FoxminerClient,
    name_index: dict[str, list[dict]],
    match_keys: list[str],
    pending_names: set[str],
) -> tuple[dict[tuple[str, str], str], list[str]]:
    """
    同名冲突逐场对账（增量版，只对差集场次涉及的冲突名做）。

    与脚本 resolve_ambiguous_names 同一逻辑：冲突名若只是某人曾用名，
    则拉其档案把 (场次, 名字) 唯一归属到人；档案只认名字，名字对应
    多个 identity 时返回空，因此依次尝试本人用过的每个唯一归属名并
    校验返回 identity 确实是本人，防止张冠李戴。
    返回 (overrides, 无法对账的名字列表)。
    """
    overrides: dict[tuple[str, str], str] = {}
    unqueryable: list[str] = []
    profile_cache: dict[str, dict] = {}

    key_set = set(match_keys)
    # 只处理差集场次里真正出现的冲突名
    conflict_names = {
        name
        for name in pending_names
        if len(name_index.get(name, [])) > 1
        and any(owner["name"] != name for owner in name_index[name])
    }

    for name in sorted(conflict_names):
        for owner in name_index[name]:
            if owner["name"] == name:
                continue
            profile = None
            for candidate in [owner["name"], *owner.get("old_names", [])]:
                if len(name_index.get(candidate, [])) != 1:
                    continue
                if candidate not in profile_cache:
                    try:
                        profile_cache[candidate] = await client.fetch_player_profile(
                            candidate
                        )
                    except FoxminerClientError as exc:
                        logger.warning(f"拉取选手档案失败 {candidate}: {exc}")
                        continue
                if profile_cache[candidate].get("identity") == owner["identity"]:
                    profile = profile_cache[candidate]
                    break
            if profile is None:
                unqueryable.append(owner["name"])
                continue
            for entry in profile.get("matches", []):
                if entry["name"] == name and entry["match_key"] in key_set:
                    overrides[(entry["match_key"], name)] = owner["name"]

    return overrides, sorted(set(unqueryable))
