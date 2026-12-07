"""
管理端数仓读写仓储

面向 /api/admin/* 提供维表（赛季/棋手/阵营）与 6 人对局的事实级增删改查：
- 所有跨表写操作由 Service 层包在同一个事务里执行，保证主从表原子一致；
- 维表删除保护（引用数 FOR UPDATE 检查）也在本层提供原语，由 Service 编排；
- 列表查询附带引用统计（对局数、登场次数、被禁场次），供前端直接展示。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def _to_json_safe(value: Any) -> Any:
    """把数据库返回值转成可安全写入 JSON 快照的基础类型"""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _row_to_dict(row: Any) -> dict[str, Any]:
    """SQLAlchemy 行对象转普通字典，并把日期等类型转成 JSON 安全类型"""
    return {key: _to_json_safe(value) for key, value in dict(row).items()}


class DWAdminRepository:
    """维表与对局事务级增删改查（admin_rw 专用）"""

    def __init__(self, session: AsyncSession):
        self.session = session

    # ==================== 赛季维表 ====================

    async def list_seasons(self) -> list[dict]:
        """全部赛季 + 各赛季对局总数，按排序权重与编码升序"""
        rows = (
            (
                await self.session.execute(
                    text(
                        "select ds.season_code, ds.season_name, ds.start_time, "
                        "ds.end_time, ds.is_current, ds.sort_order, "
                        "count(fm.match_id) as match_count "
                        "from dim_season ds "
                        "left join fact_match fm on fm.season = ds.season_code "
                        "group by ds.season_code, ds.season_name, ds.start_time, "
                        "ds.end_time, ds.is_current, ds.sort_order "
                        "order by ds.sort_order asc, ds.season_code asc"
                    )
                )
            )
            .mappings()
            .fetchall()
        )
        return [_row_to_dict(row) for row in rows]

    async def get_season(self, code: str) -> dict | None:
        """按编码取单个赛季（含对局计数），不存在返回 None"""
        row = (
            (
                await self.session.execute(
                    text(
                        "select ds.season_code, ds.season_name, ds.start_time, "
                        "ds.end_time, ds.is_current, ds.sort_order, "
                        "count(fm.match_id) as match_count "
                        "from dim_season ds "
                        "left join fact_match fm on fm.season = ds.season_code "
                        "where ds.season_code = :code "
                        "group by ds.season_code, ds.season_name, ds.start_time, "
                        "ds.end_time, ds.is_current, ds.sort_order"
                    ),
                    {"code": code},
                )
            )
            .mappings()
            .fetchone()
        )
        return _row_to_dict(row) if row else None

    async def season_exists(self, code: str) -> bool:
        """赛季编码是否已存在"""
        return (
            await self.session.execute(
                text("select 1 from dim_season where season_code = :code"),
                {"code": code},
            )
        ).scalar() is not None

    async def season_match_count_for_update(self, code: str) -> int:
        """事务内锁定统计某赛季下的对局数，供删除保护判断"""
        return int(
            (
                await self.session.execute(
                    text(
                        "select count(*) from fact_match "
                        "where season = :code for update"
                    ),
                    {"code": code},
                )
            ).scalar()
            or 0
        )

    async def insert_season(self, season: dict[str, Any]) -> None:
        """新增赛季：is_current 固定为 0，切默认赛季必须走 set_current"""
        await self.session.execute(
            text(
                "insert into dim_season "
                "(season_code, season_name, start_time, end_time, is_current, sort_order) "
                "values (:season_code, :season_name, :start_time, :end_time, 0, :sort_order)"
            ),
            season,
        )

    async def update_season(self, code: str, fields: dict[str, Any]) -> None:
        """编辑赛季名称、起止时间与排序权重（不触碰 is_current）"""
        await self.session.execute(
            text(
                "update dim_season set season_name = :season_name, "
                "start_time = :start_time, end_time = :end_time, "
                "sort_order = :sort_order where season_code = :season_code"
            ),
            {**fields, "season_code": code},
        )

    async def set_current_season(self, code: str) -> None:
        """事务内原子地把目标赛季设为唯一默认当前赛季"""
        await self.session.execute(
            text("update dim_season set is_current = 0 where is_current = 1")
        )
        await self.session.execute(
            text("update dim_season set is_current = 1 where season_code = :code"),
            {"code": code},
        )

    async def delete_season_row(self, code: str) -> None:
        """删除赛季行（调用前必须已确认无关联对局且非当前赛季）"""
        await self.session.execute(
            text("delete from dim_season where season_code = :code"), {"code": code}
        )

    # ==================== 棋手维表 ====================

    async def list_lords(self) -> list[dict]:
        """全部棋手 + 历史登场总次数，启用优先再按登场数排序"""
        rows = (
            (
                await self.session.execute(
                    text(
                        "select dl.lord_name, dl.is_enabled, "
                        "count(fmp.match_id) as match_count "
                        "from dim_lord dl "
                        "left join fact_match_player fmp "
                        "on fmp.lord_name = dl.lord_name "
                        "group by dl.lord_name, dl.is_enabled "
                        "order by dl.is_enabled desc, match_count desc, dl.lord_name asc"
                    )
                )
            )
            .mappings()
            .fetchall()
        )
        return [_row_to_dict(row) for row in rows]

    async def get_lord(self, name: str) -> dict | None:
        """按名称取单个棋手（含登场计数），不存在返回 None"""
        row = (
            (
                await self.session.execute(
                    text(
                        "select dl.lord_name, dl.is_enabled, "
                        "count(fmp.match_id) as match_count "
                        "from dim_lord dl "
                        "left join fact_match_player fmp "
                        "on fmp.lord_name = dl.lord_name "
                        "where dl.lord_name = :name "
                        "group by dl.lord_name, dl.is_enabled"
                    ),
                    {"name": name},
                )
            )
            .mappings()
            .fetchone()
        )
        return _row_to_dict(row) if row else None

    async def lord_exists(self, name: str) -> bool:
        """棋手名称是否已存在（新增去重与对局引用校验共用）"""
        return (
            await self.session.execute(
                text("select 1 from dim_lord where lord_name = :name"), {"name": name}
            )
        ).scalar() is not None

    async def lord_ref_count_for_update(self, name: str) -> int:
        """事务内锁定统计棋手历史登场次数，供删除保护判断"""
        return int(
            (
                await self.session.execute(
                    text(
                        "select count(*) from fact_match_player "
                        "where lord_name = :name for update"
                    ),
                    {"name": name},
                )
            ).scalar()
            or 0
        )

    async def insert_lord(self, name: str) -> None:
        """新增棋手，默认启用"""
        await self.session.execute(
            text("insert into dim_lord (lord_name, is_enabled) values (:name, 1)"),
            {"name": name},
        )

    async def set_lord_enabled(self, name: str, enabled: bool) -> None:
        """切换棋手上架 / 下架状态"""
        await self.session.execute(
            text("update dim_lord set is_enabled = :enabled where lord_name = :name"),
            {"enabled": 1 if enabled else 0, "name": name},
        )

    async def delete_lord_row(self, name: str) -> None:
        """删除棋手行（调用前必须已确认登场次数为 0）"""
        await self.session.execute(
            text("delete from dim_lord where lord_name = :name"), {"name": name}
        )

    # ==================== 阵营维表 ====================

    async def list_factions(self) -> list[dict]:
        """全部阵营 + 历史被禁总场次，启用优先再按名称排序"""
        rows = (
            (
                await self.session.execute(
                    text(
                        "select df.faction_name, df.is_enabled, "
                        "count(fm.match_id) as ban_count "
                        "from dim_faction df "
                        "left join fact_match fm "
                        "on fm.banned_faction = df.faction_name "
                        "group by df.faction_name, df.is_enabled "
                        "order by df.is_enabled desc, df.faction_name asc"
                    )
                )
            )
            .mappings()
            .fetchall()
        )
        return [_row_to_dict(row) for row in rows]

    async def get_faction(self, name: str) -> dict | None:
        """按名称取单个阵营（含被禁计数），不存在返回 None"""
        row = (
            (
                await self.session.execute(
                    text(
                        "select df.faction_name, df.is_enabled, "
                        "count(fm.match_id) as ban_count "
                        "from dim_faction df "
                        "left join fact_match fm "
                        "on fm.banned_faction = df.faction_name "
                        "where df.faction_name = :name "
                        "group by df.faction_name, df.is_enabled"
                    ),
                    {"name": name},
                )
            )
            .mappings()
            .fetchone()
        )
        return _row_to_dict(row) if row else None

    async def faction_exists(self, name: str) -> bool:
        """阵营名称是否已存在（新增去重与对局引用校验共用）"""
        return (
            await self.session.execute(
                text("select 1 from dim_faction where faction_name = :name"),
                {"name": name},
            )
        ).scalar() is not None

    async def faction_ref_count_for_update(self, name: str) -> int:
        """事务内锁定统计阵营历史被禁场次，供删除保护判断"""
        return int(
            (
                await self.session.execute(
                    text(
                        "select count(*) from fact_match "
                        "where banned_faction = :name for update"
                    ),
                    {"name": name},
                )
            ).scalar()
            or 0
        )

    async def insert_faction(self, name: str) -> None:
        """新增阵营，默认启用"""
        await self.session.execute(
            text(
                "insert into dim_faction (faction_name, is_enabled) values (:name, 1)"
            ),
            {"name": name},
        )

    async def set_faction_enabled(self, name: str, enabled: bool) -> None:
        """切换阵营上架 / 下架状态"""
        await self.session.execute(
            text(
                "update dim_faction set is_enabled = :enabled where faction_name = :name"
            ),
            {"enabled": 1 if enabled else 0, "name": name},
        )

    async def delete_faction_row(self, name: str) -> None:
        """删除阵营行（调用前必须已确认被禁场次为 0）"""
        await self.session.execute(
            text("delete from dim_faction where faction_name = :name"), {"name": name}
        )

    # ==================== 对局事实表 ====================

    async def list_matches(
        self,
        page: int = 1,
        page_size: int = 20,
        season: str = "",
        date_from: str = "",
        date_to: str = "",
        faction: str = "",
        search: str = "",
    ) -> dict:
        """多条件分页查询对局头信息，并附整页 6 人席位概览"""

        conditions = []
        params: dict[str, Any] = {}

        if season:
            conditions.append("fm.season = :season")
            params["season"] = season
        if date_from:
            conditions.append("fm.match_date >= :date_from")
            params["date_from"] = date_from
        if date_to:
            conditions.append("fm.match_date <= :date_to")
            params["date_to"] = date_to
        if faction:
            conditions.append("fm.banned_faction = :faction")
            params["faction"] = faction
        if search:
            # 选手 / 棋手搜索：任一座位命中即算该场命中
            conditions.append(
                "exists (select 1 from fact_match_player fmp "
                "where fmp.match_id = fm.match_id "
                "and (fmp.player_name like :search or fmp.lord_name like :search))"
            )
            params["search"] = f"%{search}%"

        where_clause = ("where " + " and ".join(conditions)) if conditions else ""

        total = int(
            (
                await self.session.execute(
                    text(f"select count(*) from fact_match fm {where_clause}"),
                    params,
                )
            ).scalar()
            or 0
        )

        headers = (
            (
                await self.session.execute(
                    text(
                        f"select fm.match_id, fm.season, fm.match_date, fm.slot_hour, "
                        f"fm.banned_faction from fact_match fm {where_clause} "
                        f"order by fm.match_date desc, fm.slot_hour desc, fm.match_id desc "
                        f"limit :limit offset :offset"
                    ),
                    {**params, "limit": page_size, "offset": (page - 1) * page_size},
                )
            )
            .mappings()
            .fetchall()
        )

        rows = [_row_to_dict(row) for row in headers]
        if rows:
            ids = [row["match_id"] for row in rows]
            placeholders = ", ".join(f":id_{idx}" for idx in range(len(ids)))
            seat_params = {f"id_{idx}": mid for idx, mid in enumerate(ids)}
            seat_rows = (
                (
                    await self.session.execute(
                        text(
                            f"select match_id, seat, player_name, lord_name, final_place "
                            f"from fact_match_player where match_id in ({placeholders}) "
                            f"order by seat asc"
                        ),
                        seat_params,
                    )
                )
                .mappings()
                .fetchall()
            )
            seats_by_match: dict[str, list[dict]] = {mid: [] for mid in ids}
            for seat_row in seat_rows:
                seats_by_match[str(seat_row["match_id"])].append(
                    {
                        "seat": int(seat_row["seat"]),
                        "player_name": str(seat_row["player_name"]),
                        "lord_name": str(seat_row["lord_name"]),
                        "final_place": int(seat_row["final_place"]),
                    }
                )
            for row in rows:
                row["players"] = sorted(
                    seats_by_match.get(row["match_id"], []),
                    key=lambda item: item["final_place"],
                )

        return {"total": total, "page": page, "page_size": page_size, "rows": rows}

    async def _load_match_with_seats(self, header: Any) -> dict:
        """把对局头信息补上 6 条席位明细，组装成完整对局快照"""
        seats = (
            (
                await self.session.execute(
                    text(
                        "select seat, player_name, lord_name, final_place "
                        "from fact_match_player where match_id = :match_id "
                        "order by seat asc"
                    ),
                    {"match_id": header["match_id"]},
                )
            )
            .mappings()
            .fetchall()
        )
        result = _row_to_dict(header)
        result["players"] = [
            {
                "seat": int(row["seat"]),
                "player_name": str(row["player_name"]),
                "lord_name": str(row["lord_name"]),
                "final_place": int(row["final_place"]),
            }
            for row in seats
        ]
        return result

    async def get_match_for_update(self, match_id: str) -> dict | None:
        """行锁读取单场对局完整数据（头信息 + 6 席位），供编辑/删除事务使用"""
        header = (
            (
                await self.session.execute(
                    text(
                        "select match_id, season, match_date, slot_hour, banned_faction "
                        "from fact_match where match_id = :match_id for update"
                    ),
                    {"match_id": match_id},
                )
            )
            .mappings()
            .fetchone()
        )
        if header is None:
            return None
        return await self._load_match_with_seats(header)

    async def get_match(self, match_id: str) -> dict | None:
        """无锁读取单场对局完整数据，供详情接口与审计后快照使用"""
        header = (
            (
                await self.session.execute(
                    text(
                        "select match_id, season, match_date, slot_hour, banned_faction "
                        "from fact_match where match_id = :match_id"
                    ),
                    {"match_id": match_id},
                )
            )
            .mappings()
            .fetchone()
        )
        if header is None:
            return None
        return await self._load_match_with_seats(header)

    async def match_exists(self, match_id: str) -> bool:
        """对局编号是否已存在（新增去重判断）"""
        return (
            await self.session.execute(
                text("select 1 from fact_match where match_id = :match_id"),
                {"match_id": match_id},
            )
        ).scalar() is not None

    async def insert_match(self, header: dict[str, Any], seats: list[dict]) -> None:
        """事务内写入对局头信息与 6 条席位明细"""
        await self.session.execute(
            text(
                "insert into fact_match "
                "(match_id, season, match_date, slot_hour, banned_faction) "
                "values (:match_id, :season, :match_date, :slot_hour, :banned_faction)"
            ),
            header,
        )
        await self.insert_match_seats(header["match_id"], seats)

    async def insert_match_seats(self, match_id: str, seats: list[dict]) -> None:
        """写入 6 条席位明细"""
        await self.session.execute(
            text(
                "insert into fact_match_player "
                "(match_id, seat, player_name, lord_name, final_place) "
                "values (:match_id, :seat, :player_name, :lord_name, :final_place)"
            ),
            [{**seat, "match_id": match_id} for seat in seats],
        )

    async def update_match_row(self, match_id: str, header: dict[str, Any]) -> None:
        """更新对局头信息（主键 match_id 不可改）"""
        await self.session.execute(
            text(
                "update fact_match set season = :season, match_date = :match_date, "
                "slot_hour = :slot_hour, banned_faction = :banned_faction "
                "where match_id = :match_id"
            ),
            {**header, "match_id": match_id},
        )

    async def delete_match_seats(self, match_id: str) -> None:
        """删除一场对局的全部席位明细"""
        await self.session.execute(
            text("delete from fact_match_player where match_id = :match_id"),
            {"match_id": match_id},
        )

    async def delete_match_row(self, match_id: str) -> None:
        """删除对局头信息行"""
        await self.session.execute(
            text("delete from fact_match where match_id = :match_id"),
            {"match_id": match_id},
        )

    # ==================== 选手昵称合并（二期） ====================

    async def list_all_match_ids(self) -> set[str]:
        """库内全部对局编号集合，供外部增量采集做差集比对"""
        rows = await self.session.execute(text("select match_id from fact_match"))
        return {str(row[0]) for row in rows.fetchall()}

    async def list_season_windows(self) -> list[dict]:
        """赛季时间窗口列表（按开赛时间倒序，精确到秒），供采集审核按日期整点预填赛季"""
        rows = (
            (
                await self.session.execute(
                    text(
                        "select season_code, start_time, end_time "
                        "from dim_season "
                        "order by start_time desc, sort_order desc, season_code desc"
                    )
                )
            )
            .mappings()
            .fetchall()
        )
        return [
            {
                "season_code": row["season_code"],
                "start_time": row["start_time"].isoformat()
                if row["start_time"]
                else "",
                "end_time": row["end_time"].isoformat() if row["end_time"] else None,
            }
            for row in rows
        ]

    async def list_known_player_names(self) -> set[str]:
        """库内出现过的全部选手昵称集合，供采集审核识别「库外首次出现」"""
        rows = await self.session.execute(
            text("select distinct player_name from fact_match_player")
        )
        return {str(row[0]) for row in rows.fetchall()}

    async def player_name_exists(self, name: str) -> bool:
        """某昵称在库内是否有过出场记录"""
        return (
            await self.session.execute(
                text(
                    "select 1 from fact_match_player where player_name = :name limit 1"
                ),
                {"name": name},
            )
        ).scalar() is not None

    async def player_name_exists_exact(self, name: str) -> bool:
        """某昵称（严格区分大小写）在库内是否有过出场记录"""
        return (
            await self.session.execute(
                text(
                    "select 1 from fact_match_player "
                    "where player_name = :name "
                    "and player_name = :name collate utf8mb4_bin limit 1"
                ),
                {"name": name},
            )
        ).scalar() is not None

    async def get_player_match_count(self, name: str) -> int:
        """查询某选手（严格区分大小写）在库内的历史出场总场次"""
        count = (
            await self.session.execute(
                text(
                    "select count(*) from fact_match_player "
                    "where player_name = :name "
                    "and player_name = :name collate utf8mb4_bin"
                ),
                {"name": name},
            )
        ).scalar()
        return int(count or 0)

    async def list_players_summary(self) -> list[dict]:
        """聚合库内全部参赛选手的历史出场统计（按大小写严格分组），供后台选手管理页展示"""
        rows = (
            (
                await self.session.execute(
                    text(
                        "select "
                        "fmp.player_name collate utf8mb4_bin as player_name, "
                        "count(*) as matches, "
                        "sum(fmp.final_place = 1) as wins, "
                        "round(sum(fmp.final_place = 1) / count(*) * 100, 1) as win_rate, "
                        "round(avg(fmp.final_place), 2) as avg_place, "
                        "max(fm.match_date) as last_match_date "
                        "from fact_match_player fmp "
                        "inner join fact_match fm on fm.match_id = fmp.match_id "
                        "group by fmp.player_name collate utf8mb4_bin "
                        "order by matches desc, last_match_date desc, player_name asc"
                    )
                )
            )
            .mappings()
            .fetchall()
        )
        return [
            {
                "player_name": str(row["player_name"]),
                "matches": int(row["matches"] or 0),
                "wins": int(row["wins"] or 0),
                "win_rate": float(_to_json_safe(row["win_rate"]) or 0.0),
                "avg_place": float(_to_json_safe(row["avg_place"]) or 0.0),
                "last_match_date": str(_to_json_safe(row["last_match_date"]) or ""),
            }
            for row in rows
        ]

    async def merge_preview(
        self, from_name: str, to_name: str
    ) -> tuple[list[dict], list[dict]]:
        """合并/改名预检：返回受影响对局列表与同场冲突对局列表

        - 名字比较严格区分大小写（避免 utf8mb4_general_ci 导致纯改大小写触发误判）；
        - 同场冲突限定为同一场内不同座位（f1.seat != f2.seat）同时出现 from_name 与 to_name。
        """
        affected_rows = await self.session.execute(
            text(
                "select fmp.match_id, fmp.seat, fm.season, fm.match_date "
                "from fact_match_player fmp "
                "inner join fact_match fm on fm.match_id = fmp.match_id "
                "where fmp.player_name = :from_name "
                "and fmp.player_name = :from_name collate utf8mb4_bin "
                "order by fm.match_date desc, fm.slot_hour desc",
            ),
            {"from_name": from_name},
        )
        affected = [
            {
                "match_id": row[0],
                "seat": int(row[1]),
                "season": row[2],
                "match_date": str(row[3]),
            }
            for row in affected_rows.fetchall()
        ]

        conflict_rows = await self.session.execute(
            text(
                "select distinct fm.match_id, fm.match_date "
                "from fact_match_player f1 "
                "inner join fact_match_player f2 "
                "  on f1.match_id = f2.match_id and f1.seat != f2.seat "
                "inner join fact_match fm on fm.match_id = f1.match_id "
                "where f1.player_name = :from_name "
                "  and f1.player_name = :from_name collate utf8mb4_bin "
                "  and f2.player_name = :to_name "
                "  and f2.player_name = :to_name collate utf8mb4_bin "
                "order by fm.match_date desc",
            ),
            {"from_name": from_name, "to_name": to_name},
        )
        conflicts = [
            {"match_id": row[0], "match_date": str(row[1])}
            for row in conflict_rows.fetchall()
        ]
        return affected, conflicts

    async def merge_execute_rows(self, from_name: str, to_name: str) -> list[dict]:
        """事务内执行昵称改写/合并，返回被修改的 (match_id, seat, 原名) 精确快照

        调用前必须已通过 merge_preview 确认无同场冲突。
        """
        snapshot_rows = await self.session.execute(
            text(
                "select match_id, seat from fact_match_player "
                "where player_name = :from_name "
                "and player_name = :from_name collate utf8mb4_bin for update"
            ),
            {"from_name": from_name},
        )
        snapshot = [
            {"match_id": row[0], "seat": int(row[1]), "old_name": from_name}
            for row in snapshot_rows.fetchall()
        ]
        await self.session.execute(
            text(
                "update fact_match_player set player_name = :to_name "
                "where player_name = :from_name "
                "and player_name = :from_name collate utf8mb4_bin"
            ),
            {"from_name": from_name, "to_name": to_name},
        )
        return snapshot

    async def restore_player_rows(
        self, expected_current_name: str, rows: list[dict]
    ) -> tuple[int, int]:
        """按 (match_id, seat) 精准还原合并/改名前的昵称，且只还原现名仍是
        目标名（expected_current_name）且同场不会撞名的行。

        返回 (实际还原行数, 现名已变化或同场撞名被跳过的行数)。
        """
        restored = 0
        skipped = 0
        for row in rows:
            match_id = row["match_id"]
            seat = int(row["seat"])
            old_name = str(row["old_name"])
            # 若还原后同一局其他座位已出现 old_name（例如还原前手工编辑过），跳过防撞名
            conflict = (
                await self.session.execute(
                    text(
                        "select 1 from fact_match_player "
                        "where match_id = :match_id "
                        "and player_name = :old_name "
                        "and player_name = :old_name collate utf8mb4_bin "
                        "and seat != :seat limit 1"
                    ),
                    {"match_id": match_id, "old_name": old_name, "seat": seat},
                )
            ).scalar()
            if conflict is not None:
                skipped += 1
                continue

            result = await self.session.execute(
                text(
                    "update fact_match_player set player_name = :name "
                    "where match_id = :match_id and seat = :seat "
                    "and player_name = :expected "
                    "and player_name = :expected collate utf8mb4_bin"
                ),
                {
                    "name": old_name,
                    "match_id": match_id,
                    "seat": seat,
                    "expected": expected_current_name,
                },
            )
            if int(result.rowcount or 0) > 0:
                restored += 1
            else:
                skipped += 1
        return restored, skipped

    # ==================== ES 值域同步辅助 ====================

    async def list_distinct_values(
        self, table_name: str, column_name: str
    ) -> list[str]:
        """去重读取指定列的全部非空取值，供 ES 值域对齐使用

        表名与列名来自服务层维护的固定映射（ALL_SYNC_COLUMNS），不接受
        外部输入拼接，此处用反引号包裹只为保留字兜底。
        """
        rows = await self.session.execute(
            text(
                f"select distinct `{column_name}` from `{table_name}` "
                f"where `{column_name}` is not null"
            )
        )
        return [str(row[0]) for row in rows.fetchall()]
