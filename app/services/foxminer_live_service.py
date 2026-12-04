"""
foxminer 实时对局快照服务

供预测页「拉取实时名单 / 仅拉阵容」按钮经后端代理拉取当前场次快照，
并归一化为前端可直接消费的最小结构。归一化只提取表单回填所需字段
（选手名 / 棋手 / 禁用阵营），倍率、卡包等业务外字段一律丢弃，保持
预测模型输入域干净（遵循不引入 odds 类字段的既有决策）。

选手名按 admin.player_alias_map 做逐字符精确转换（曾用名 -> 标准名）：
只在名字与映射键完全相等且标准名非空时替换，不做子串 / 拼音 /
编辑距离等任何模糊匹配；admin 库不可用时降级为空映射不影响主流程。
"""

from app.clients.mysql_client_manager import admin_mysql_client_manager
from app.core.log import logger
from app.repositories.mysql.admin.admin_alias_repository import AdminAliasRepository
from app.services.foxminer_client import FoxminerClient, FoxminerClientError

# foxminer 侧有本场快照可回填的两种状态：live=投注窗口内，recent=已开赛但
# 数据仍在保留期（约投注结束后 30 分钟），后者可用于事后复盘回填
LIVE_STATUSES = ("live", "recent")
SEAT_COUNT = 6


def normalize_live_payload(
    payload: object, alias_map: dict[str, str] | None = None
) -> dict:
    """把 foxminer /api/live/current 的原始返回压缩成回填所需的精简结构

    容错原则：顶层不是 dict 视为接口结构异常抛错；其余字段缺失或类型
    不符一律降级为空值，保证前端拿到可渲染的确定结构而不是半截报错。
    alias_map 为 {曾用名: 标准名}，None 表示不做转换。
    """
    if not isinstance(payload, dict):
        raise FoxminerClientError("实时接口返回结构异常")

    alias_map = alias_map or {}
    status = payload.get("status")
    has_snapshot = status in LIVE_STATUSES

    mode = payload.get("mode")
    mode = mode if isinstance(mode, str) and mode else None
    # foxminer 偶用站内品牌名「万象棋」标注万象大赛场次，统一归一为
    # 本库模式名，前端只需按「万象大赛」一个值判断
    if mode == "万象棋":
        mode = "万象大赛"

    event_id = payload.get("event_id")
    event_start = (
        str(event_id).split("|", 1)[0]
        if isinstance(event_id, str) and event_id
        else None
    )

    faction = payload.get("disabled_faction")
    faction = faction if isinstance(faction, str) and faction else None

    # 棋手依赖 character_observed_at 出现才视为识别完成；未识别时 lord 置空，
    # 前端提示用户约开赛 2 分钟后再次拉取
    characters_ready = bool(payload.get("character_observed_at"))

    players: list[dict] = []
    used_seats: set[int] = set()
    raw_players = payload.get("players")
    if has_snapshot and isinstance(raw_players, list):
        for row in raw_players:
            if not isinstance(row, dict):
                continue
            name = row.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            raw_name = name.strip()
            # 严格精确匹配：仅与映射键逐字符完全相等（区分大小写与空格
            # 符号）且标准名非空时才替换，单次查表不做链式推断
            canonical = alias_map.get(raw_name)
            if isinstance(canonical, str) and canonical.strip():
                canonical = canonical.strip()
                # 自映射等价于未命中，避免提示「已转换」计数失真
                mapped = canonical != raw_name
            else:
                canonical = raw_name
                mapped = False
            # 座位优先取 foxminer 自带 position（1~6 合法且未被占用），
            # 缺失 / 非法 / 冲突时按顺序补第一个空位，防止席位错位
            position = row.get("position")
            if (
                isinstance(position, int)
                and not isinstance(position, bool)
                and 1 <= position <= SEAT_COUNT
                and position not in used_seats
            ):
                seat = position
            else:
                seat = next(
                    (
                        index
                        for index in range(1, SEAT_COUNT + 1)
                        if index not in used_seats
                    ),
                    None,
                )
                if seat is None:
                    continue  # 超过 6 席的异常数据直接丢弃
            used_seats.add(seat)
            lord = row.get("character_name")
            players.append({
                "seat": seat,
                "name": canonical,
                "raw_name": raw_name,
                "mapped": mapped,
                "lord": (
                    lord.strip()
                    if characters_ready and isinstance(lord, str) and lord.strip()
                    else None
                ),
            })
        # 座位号升序输出，保证数组顺序与座位号一致，前端按 seat 取值不错位
        players.sort(key=lambda item: item["seat"])

    return {
        "status": status if has_snapshot else "waiting",
        "mode": mode,
        "event_start": event_start,
        "disabled_faction": faction,
        "characters_ready": characters_ready,
        "players": players,
    }


async def _load_alias_map() -> dict[str, str]:
    """只读载入曾用名映射表；admin 库不可用时降级为空映射并告警"""
    try:
        async with admin_mysql_client_manager.session_factory() as session:
            return await AdminAliasRepository(session).load_alias_map()
    except Exception as exc:
        logger.warning(f"实时名单曾用名映射载入失败，本次不做转换：{exc}")
        return {}


async def fetch_live_snapshot() -> dict:
    """拉取 foxminer 当前场次实时快照并归一化（含曾用名精确转换）

    单次点击单次请求：客户端现场创建、用完即关（与 admin 采集链路
    同模式），复用 FoxminerClient 的白名单 / 频控 / 超时 / 体积上限。
    """
    client = FoxminerClient()
    try:
        payload = await client.fetch_live_current()
    finally:
        await client.close()
    return normalize_live_payload(payload, await _load_alias_map())
