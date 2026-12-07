"""
管理端采集暂存仓储

负责 admin.ingest_staging_match 表的读写：
- 外部增量拉取的新场次先落这里，支持跨会话分批核对（刷新页面不丢进度）；
- 待审 / 已忽略状态管理，入库成功后删除对应暂存行。
seats_json / raw_seats_json 由服务层组装，本层只负责存取。
"""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# 名字解析类警告：当座位被人工指认或命中全局映射后即可清除
NAME_RESOLUTION_WARNINGS = frozenset({"ambiguous_name", "unmapped_name", "new_player"})


def resolve_season_for_match(
    season_windows: list[dict], match_date: str, slot_hour: int
) -> str | None:
    """按对局本地时间（日期 + 整点）精确匹配赛季：[start_time, end_time) 半开区间。

    season_windows 需按 start_time 倒序传入，使最新开启的赛季优先命中。
    """
    try:
        target_dt = datetime.fromisoformat(f"{match_date}T{int(slot_hour):02d}:00:00")
    except ValueError:
        return None
    for window in season_windows:
        raw_start = str(window.get("start_time") or "")
        if not raw_start:
            continue
        start_dt = datetime.fromisoformat(raw_start)
        raw_end = window.get("end_time")
        end_dt = datetime.fromisoformat(str(raw_end)) if raw_end else None
        if target_dt >= start_dt and (end_dt is None or target_dt < end_dt):
            return str(window["season_code"])
    return None


def sync_duplicate_warnings(seats: list[dict]) -> int:
    """重算同场重名警告（duplicated_in_match）并返回整场 has_warning (0/1)"""
    names = [str(seat.get("player_name", "")) for seat in seats]
    for seat in seats:
        warnings = [w for w in seat.get("warnings", []) if w != "duplicated_in_match"]
        if names.count(str(seat.get("player_name", ""))) > 1:
            warnings.append("duplicated_in_match")
        seat["warnings"] = warnings
    return int(any(seat.get("warnings") for seat in seats))


class AdminIngestRepository:
    """外部采集对局待审暂存表的读写仓储"""

    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _row_to_dict(row: Any) -> dict:
        result = dict(row)
        # JSON 列还原为席位列表结构
        result["raw_seats"] = json.loads(result.pop("raw_seats_json"))
        result["seats"] = json.loads(result.pop("seats_json"))
        result["has_warning"] = int(result["has_warning"])
        return result

    async def list_staging(
        self,
        status: str = "pending",
        warning_filter: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """分页查询暂存对局：pending / ignored，可再按是否含警告过滤"""

        conditions = ["status = :status"]
        params: dict[str, Any] = {"status": status}
        if warning_filter == "warning":
            conditions.append("has_warning = 1")
        elif warning_filter == "clean":
            conditions.append("has_warning = 0")
        where_clause = "where " + " and ".join(conditions)

        total = int(
            (
                await self.session.execute(
                    text(f"select count(*) from ingest_staging_match {where_clause}"),
                    params,
                )
            ).scalar()
            or 0
        )
        rows = (
            (
                await self.session.execute(
                    text(
                        f"select match_id, status, season, match_date, slot_hour, "
                        f"banned_faction, raw_seats_json, seats_json, has_warning, "
                        f"fetched_at from ingest_staging_match {where_clause} "
                        f"order by match_date desc, slot_hour desc "
                        f"limit :limit offset :offset"
                    ),
                    {**params, "limit": page_size, "offset": (page - 1) * page_size},
                )
            )
            .mappings()
            .fetchall()
        )
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "rows": [self._row_to_dict(row) for row in rows],
        }

    async def staging_stats(self) -> dict:
        """待审 / 已忽略 / 含警告计数，供审核页顶部统计条"""
        rows = await self.session.execute(
            text(
                "select status, has_warning, count(*) as cnt "
                "from ingest_staging_match group by status, has_warning"
            )
        )
        stats = {"pending": 0, "pending_warning": 0, "ignored": 0}
        for status, has_warning, cnt in rows.fetchall():
            if status == "pending":
                stats["pending"] += int(cnt)
                if int(has_warning):
                    stats["pending_warning"] += int(cnt)
            elif status == "ignored":
                stats["ignored"] += int(cnt)
        return stats

    async def get_staging(self, match_id: str) -> dict | None:
        """按编号取单条暂存对局，不存在返回 None"""
        row = (
            (
                await self.session.execute(
                    text(
                        "select match_id, status, season, match_date, slot_hour, "
                        "banned_faction, raw_seats_json, seats_json, has_warning, "
                        "fetched_at from ingest_staging_match where match_id = :id"
                    ),
                    {"id": match_id},
                )
            )
            .mappings()
            .fetchone()
        )
        return self._row_to_dict(row) if row else None

    async def staging_exists(self, match_id: str) -> bool:
        """暂存表中是否已存在（含已忽略：已忽略的场次不再重复弹出）"""
        return (
            await self.session.execute(
                text("select 1 from ingest_staging_match where match_id = :id"),
                {"id": match_id},
            )
        ).scalar() is not None

    async def list_staged_ids(self) -> set[str]:
        """暂存表全部编号（含已忽略），采集差集比对用"""
        rows = await self.session.execute(
            text("select match_id from ingest_staging_match")
        )
        return {str(row[0]) for row in rows.fetchall()}

    async def upsert_staging(self, staging: dict[str, Any]) -> None:
        """写入一条待审对局（同编号重复拉取时以最新抓取覆盖）"""
        await self.session.execute(
            text(
                "insert into ingest_staging_match "
                "(match_id, status, season, match_date, slot_hour, banned_faction, "
                " raw_seats_json, seats_json, has_warning) "
                "values (:match_id, 'pending', :season, :match_date, :slot_hour, "
                ":banned_faction, :raw_seats_json, :seats_json, :has_warning) "
                "on duplicate key update status = 'pending', season = :season, "
                "match_date = :match_date, slot_hour = :slot_hour, "
                "banned_faction = :banned_faction, "
                "raw_seats_json = :raw_seats_json, seats_json = :seats_json, "
                "has_warning = :has_warning"
            ),
            {
                "match_id": staging["match_id"],
                "season": staging["season"],
                "match_date": staging["match_date"],
                "slot_hour": staging["slot_hour"],
                "banned_faction": staging["banned_faction"],
                "raw_seats_json": json.dumps(staging["raw_seats"], ensure_ascii=False),
                "seats_json": json.dumps(staging["seats"], ensure_ascii=False),
                "has_warning": staging["has_warning"],
            },
        )

    async def update_staging_seats(
        self, match_id: str, seats: list[dict], has_warning: int
    ) -> None:
        """座位指认后更新当前待入库席位与警告标记"""
        await self.session.execute(
            text(
                "update ingest_staging_match set seats_json = :seats_json, "
                "has_warning = :has_warning where match_id = :id"
            ),
            {
                "seats_json": json.dumps(seats, ensure_ascii=False),
                "has_warning": has_warning,
                "id": match_id,
            },
        )

    async def set_status(self, match_ids: list[str], status: str) -> int:
        """批量切换暂存状态（忽略 / 恢复待审），返回实际更新的行数"""
        if not match_ids:
            return 0
        placeholders = ", ".join(f":id_{idx}" for idx in range(len(match_ids)))
        params = {f"id_{idx}": mid for idx, mid in enumerate(match_ids)}
        result = await self.session.execute(
            text(
                f"update ingest_staging_match set status = :status "
                f"where match_id in ({placeholders})"
            ),
            {**params, "status": status},
        )
        return int(result.rowcount or 0)

    async def delete_staged(self, match_ids: list[str]) -> int:
        """入库成功后清理暂存行，返回删除行数"""
        if not match_ids:
            return 0
        placeholders = ", ".join(f":id_{idx}" for idx in range(len(match_ids)))
        params = {f"id_{idx}": mid for idx, mid in enumerate(match_ids)}
        result = await self.session.execute(
            text(
                f"delete from ingest_staging_match "
                f"where match_id in ({placeholders}) and status = 'pending'"
            ),
            params,
        )
        return int(result.rowcount or 0)

    async def refresh_pending_with_alias_map(self, alias_map: dict[str, str]) -> int:
        """
        映射规则更新后联动刷新所有待审场次的席位名、警告标签与 has_warning。

        仅重写仍命中映射规则的非人工指认（source != 'manual'）席位；
        命中后自动清除名字解析类警告、重算同场重名与整场 has_warning 一并落库。
        """
        refreshed = 0
        rows = (
            await self.session.execute(
                text(
                    "select match_id, seats_json, has_warning "
                    "from ingest_staging_match where status = 'pending'"
                )
            )
        ).fetchall()
        for match_id, seats_json, old_has_warning in rows:
            seats: list[dict] = json.loads(seats_json)
            changed = False
            for seat in seats:
                if seat.get("source") == "manual":
                    continue
                current_name = str(seat.get("player_name", ""))
                canonical = alias_map.get(current_name)
                if canonical and canonical != current_name:
                    seat.setdefault("origin_name", current_name)
                    seat.setdefault("assigned_from", current_name)
                    seat["player_name"] = canonical
                    seat["source"] = "alias"
                    seat["warnings"] = [
                        w
                        for w in seat.get("warnings", [])
                        if w not in NAME_RESOLUTION_WARNINGS
                    ]
                    changed = True
            if changed:
                new_has_warning = sync_duplicate_warnings(seats)
                await self.session.execute(
                    text(
                        "update ingest_staging_match "
                        "set seats_json = :seats_json, has_warning = :has_warning "
                        "where match_id = :id"
                    ),
                    {
                        "seats_json": json.dumps(seats, ensure_ascii=False),
                        "has_warning": new_has_warning,
                        "id": match_id,
                    },
                )
                refreshed += 1
        return refreshed

    async def count_pending_player_hits(self) -> dict[str, int]:
        """统计所有待审（pending）对局中每位选手命中的场次数"""
        counts: dict[str, int] = {}
        rows = (
            await self.session.execute(
                text(
                    "select seats_json from ingest_staging_match "
                    "where status = 'pending'"
                )
            )
        ).fetchall()
        for (seats_json,) in rows:
            seats: list[dict] = json.loads(seats_json)
            seen = {
                str(seat.get("player_name", "")).strip()
                for seat in seats
                if str(seat.get("player_name", "")).strip()
            }
            for name in seen:
                counts[name] = counts.get(name, 0) + 1
        return counts

    async def rename_pending_player(
        self, from_name: str, to_name: str, known_players: set[str]
    ) -> int:
        """选手改名/合并后，联动替换所有待审（pending）对局中的同名座位并重算告警"""
        updated = 0
        rows = (
            await self.session.execute(
                text(
                    "select match_id, seats_json from ingest_staging_match "
                    "where status = 'pending'"
                )
            )
        ).fetchall()
        for match_id, seats_json in rows:
            seats: list[dict] = json.loads(seats_json)
            changed = False
            for seat in seats:
                if str(seat.get("player_name", "")) != from_name:
                    continue
                seat.setdefault("origin_name", from_name)
                seat["assigned_from"] = from_name
                seat["player_name"] = to_name
                seat["source"] = "manual"
                warnings = [
                    w
                    for w in seat.get("warnings", [])
                    if w not in NAME_RESOLUTION_WARNINGS
                ]
                if to_name not in known_players:
                    warnings.append("new_player")
                seat["warnings"] = warnings
                changed = True
            if changed:
                new_has_warning = sync_duplicate_warnings(seats)
                await self.session.execute(
                    text(
                        "update ingest_staging_match "
                        "set seats_json = :seats_json, has_warning = :has_warning "
                        "where match_id = :id"
                    ),
                    {
                        "seats_json": json.dumps(seats, ensure_ascii=False),
                        "has_warning": new_has_warning,
                        "id": match_id,
                    },
                )
                updated += 1
        return updated

    async def recheck_pending_warnings(
        self,
        *,
        season_windows: list[dict],
        lords: set[str],
        factions: set[str],
    ) -> int:
        """
        维表补录或再次拉取后，复核待审警告场次的维表/赛季有效性：
        已补录的棋手/阵营/赛季自动消除对应警告，并同步更新 season 与 has_warning。
        """
        updated = 0
        rows = (
            await self.session.execute(
                text(
                    "select match_id, season, match_date, slot_hour, "
                    "banned_faction, seats_json, has_warning "
                    "from ingest_staging_match "
                    "where status = 'pending' and has_warning = 1"
                )
            )
        ).fetchall()
        for (
            match_id,
            old_season,
            match_date,
            slot_hour,
            banned_faction,
            seats_json,
            old_has_warning,
        ) in rows:
            seats: list[dict] = json.loads(seats_json)
            changed = False

            for seat in seats:
                warnings = list(seat.get("warnings", []))
                if "unknown_lord" in warnings and seat.get("lord_name") in lords:
                    warnings = [w for w in warnings if w != "unknown_lord"]
                    changed = True
                if "unknown_faction" in warnings and (
                    not banned_faction or banned_faction in factions
                ):
                    warnings = [w for w in warnings if w != "unknown_faction"]
                    changed = True
                if warnings != seat.get("warnings", []):
                    seat["warnings"] = warnings

            new_season = old_season
            had_no_season = any(
                "no_season_window" in seat.get("warnings", []) for seat in seats
            )
            if not old_season or had_no_season:
                resolved = resolve_season_for_match(
                    season_windows, str(match_date), int(slot_hour)
                )
                if resolved:
                    new_season = resolved
                    for seat in seats:
                        if "no_season_window" in seat.get("warnings", []):
                            seat["warnings"] = [
                                w for w in seat["warnings"] if w != "no_season_window"
                            ]
                    changed = True

            if changed:
                new_has_warning = sync_duplicate_warnings(seats)
                await self.session.execute(
                    text(
                        "update ingest_staging_match "
                        "set season = :season, seats_json = :seats_json, "
                        "has_warning = :has_warning where match_id = :id"
                    ),
                    {
                        "season": new_season,
                        "seats_json": json.dumps(seats, ensure_ascii=False),
                        "has_warning": new_has_warning,
                        "id": match_id,
                    },
                )
                updated += 1
        return updated
