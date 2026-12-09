"""
数仓统计仓储

面向前端数据页面（数据大盘、选手榜、选手详情、棋手榜、棋手详情、对局记录）的只读聚合查询。
支持多赛季维度切换（S1 / S2 / all 全部赛季）：
- season="all" 时跨全部赛季汇总生涯数据
- season="S1" / "S2" 时严格限定在该赛季内聚合（含近 8 场状态与排名）
- season="" 时自动读取 dim_season 中 is_current=1 的默认当前赛季
"""

from decimal import Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

# 选手榜允许的排序字段白名单：接口参数 -> SQL 列别名。
PLAYER_SORT_COLUMNS = {
    "matches": "matches",
    "win_rate": "win_rate",
    "recent_win_rate": "recent_win_rate",
    "top3_rate": "top3_rate",
    "avg_place": "avg_place",
}

# 选手 / 棋手两条聚合链路共用的同一组指标表达式，保证口径一致
_PLAYER_METRICS = """
    count(*) as matches,
    sum(final_place = 1) as wins,
    round(sum(final_place = 1) / count(*) * 100, 2) as win_rate,
    round(sum(final_place <= 3) / count(*) * 100, 2) as top3_rate,
    round(avg(final_place), 2) as avg_place
"""


def _float_rows(rows) -> list[dict]:
    """把聚合结果行转成字典列表，并把 MySQL 返回的 Decimal 归一成 float"""

    return [
        {
            key: float(value) if isinstance(value, Decimal) else value
            for key, value in row.items()
        }
        for row in rows
    ]


class DWStatsRepository:
    """负责选手 / 棋手 / 对局维度的多赛季胜率聚合统计"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def resolve_season(self, season: str | None) -> str | None:
        """解析目标赛季：'all' 返回 None（不过滤），空串读取默认当前赛季，其余返回大写编码"""
        cleaned = (season or "").strip()
        if cleaned.lower() == "all":
            return None
        if cleaned:
            return cleaned.upper()
        try:
            res = await self.session.execute(
                text(
                    "select season_code from dim_season "
                    "where is_current = 1 order by sort_order desc limit 1"
                )
            )
            code = res.scalar()
            return str(code) if code else "S1"
        except Exception:
            return "S1"

    async def list_seasons(self) -> dict:
        """查询赛季列表、各赛季对局规模及默认当前赛季编码"""
        try:
            sql = """
                select
                    ds.season_code as code,
                    ds.season_name as name,
                    ds.start_time,
                    ds.end_time,
                    ds.is_current,
                    count(fm.match_id) as matches,
                    max(fm.match_date) as latest_date
                from dim_season ds
                left join fact_match fm on fm.season = ds.season_code
                group by
                    ds.season_code,
                    ds.season_name,
                    ds.start_time,
                    ds.end_time,
                    ds.is_current,
                    ds.sort_order
                order by ds.sort_order asc, ds.season_code asc
            """
            rows = (await self.session.execute(text(sql))).mappings().fetchall()
        except Exception:
            rows = []

        if not rows:
            total_res = await self.session.execute(
                text("select count(*) from fact_match")
            )
            total_cnt = int(total_res.scalar() or 0)
            return {
                "current": "S1",
                "total_matches": total_cnt,
                "seasons": [
                    {
                        "code": "S1",
                        "name": "S1 赛季",
                        "start_time": "2026-10-01 00:00:00",
                        "end_time": None,
                        "is_current": True,
                        "matches": total_cnt,
                        "latest_date": None,
                    }
                ],
            }

        seasons_out = []
        current_code = str(rows[0]["code"])
        total_matches = 0
        for row in rows:
            cnt = int(row["matches"] or 0)
            total_matches += cnt
            is_curr = bool(row["is_current"])
            if is_curr:
                current_code = str(row["code"])
            seasons_out.append(
                {
                    "code": str(row["code"]),
                    "name": str(row["name"]),
                    "start_time": str(row["start_time"]) if row["start_time"] else None,
                    "end_time": str(row["end_time"]) if row["end_time"] else None,
                    "is_current": is_curr,
                    "matches": cnt,
                    "latest_date": str(row["latest_date"])
                    if row["latest_date"]
                    else None,
                }
            )

        return {
            "current": current_code,
            "total_matches": total_matches,
            "seasons": seasons_out,
        }

    async def list_players(
        self,
        search: str = "",
        min_matches: int = 0,
        sort_by: str = "matches",
        order: str = "desc",
        page: int = 1,
        page_size: int = 20,
        season: str = "",
    ) -> dict:
        """分页查询选手榜：支持按赛季筛选、姓名搜索、场次下限与列头排序"""

        target_season = await self.resolve_season(season)
        sort_column = PLAYER_SORT_COLUMNS[sort_by]
        direction = "desc" if order == "desc" else "asc"
        offset = (page - 1) * page_size

        conditions = ["1 = 1"]
        if target_season:
            conditions.append("fm.season = :season")
        if search:
            conditions.append("instr(fmp.player_name, :search) > 0")
        where_clause = "where " + " and ".join(conditions)

        sql = f"""
            with ranked as (
                select
                    fmp.player_name,
                    fmp.final_place,
                    row_number() over (
                        partition by fmp.player_name
                        order by fm.match_date desc, fm.slot_hour desc, fm.match_id desc
                    ) as rn
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                {where_clause}
            )
            select
                player_name as player,
                {_PLAYER_METRICS},
                sum(case when rn <= 8 then 1 else 0 end) as recent_matches,
                round(
                    sum(case when rn <= 8 and final_place = 1 then 1 else 0 end)
                    / sum(case when rn <= 8 then 1 else 0 end) * 100,
                    2
                ) as recent_win_rate
            from ranked
            group by player_name
            having matches >= :min_matches
            order by {sort_column} {direction}, matches desc
            limit :page_size offset :offset
        """
        params = {
            "season": target_season,
            "search": search,
            "min_matches": min_matches,
            "page_size": page_size,
            "offset": offset,
        }
        result = await self.session.execute(text(sql), params)
        rows = _float_rows(result.mappings().fetchall())

        count_sql = f"""
            select count(*) as total
            from (
                select fmp.player_name
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                {where_clause}
                group by fmp.player_name
                having count(*) >= :min_matches
            ) as filtered
        """
        count_result = await self.session.execute(text(count_sql), params)
        total = count_result.scalar() or 0

        return {
            "rows": rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "season": target_season or "all",
        }

    async def get_player(self, player_name: str, season: str = "") -> dict | None:
        """查询单个选手在指定赛季的总指标和分棋手胜率明细"""

        target_season = await self.resolve_season(season)
        season_clause = "and fm.season = :season" if target_season else ""
        params = {"player_name": player_name, "season": target_season}

        summary_sql = f"""
            select
                fmp.player_name as player,
                count(*) as matches,
                sum(fmp.final_place = 1) as wins,
                round(sum(fmp.final_place = 1) / count(*) * 100, 2) as win_rate,
                round(sum(fmp.final_place <= 3) / count(*) * 100, 2) as top3_rate,
                round(avg(fmp.final_place), 2) as avg_place
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.player_name = :player_name {season_clause}
            group by fmp.player_name
        """
        summary_result = await self.session.execute(text(summary_sql), params)
        summary_rows = _float_rows(summary_result.mappings().fetchall())

        if not summary_rows:
            # 若该选手在其他赛季存在而本赛季暂无出场，返回 0 场空档案而非 404，保障抽屉内切换赛季顺滑
            exists_res = await self.session.execute(
                text(
                    "select 1 from fact_match_player where player_name = :player_name limit 1"
                ),
                {"player_name": player_name},
            )
            if exists_res.scalar() is None:
                return None
            return {
                "player": player_name,
                "matches": 0,
                "wins": 0,
                "win_rate": 0.0,
                "top3_rate": 0.0,
                "avg_place": 0.0,
                "recent_matches": 0,
                "recent_win_rate": 0.0,
                "recent_8": {
                    "matches": 0,
                    "wins": 0,
                    "win_rate": 0.0,
                    "top3_rate": 0.0,
                    "avg_place": 0.0,
                    "records": [],
                },
                "lord_stats": [],
            }

        lord_sql = f"""
            select
                fmp.lord_name as lord,
                count(*) as matches,
                sum(fmp.final_place = 1) as wins,
                round(sum(fmp.final_place = 1) / count(*) * 100, 2) as win_rate,
                round(sum(fmp.final_place <= 3) / count(*) * 100, 2) as top3_rate
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.player_name = :player_name {season_clause}
            group by fmp.lord_name
            order by matches desc
        """
        lord_result = await self.session.execute(text(lord_sql), params)

        recent_sql = f"""
            select
                fm.match_id,
                fm.match_date,
                fmp.final_place as place,
                fmp.lord_name as lord
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.player_name = :player_name {season_clause}
            order by fm.match_date desc, fm.slot_hour desc, fmp.match_id desc
            limit 8
        """
        recent_result = await self.session.execute(text(recent_sql), params)
        recent_records = [
            {
                "match_id": row["match_id"],
                "match_date": str(row["match_date"])
                if row["match_date"] is not None
                else "",
                "place": int(row["place"]),
                "lord": row["lord"],
            }
            for row in recent_result.mappings().fetchall()
        ]
        recent_count = len(recent_records)
        recent_wins = sum(1 for item in recent_records if item["place"] == 1)
        recent_top3 = sum(1 for item in recent_records if item["place"] <= 3)
        recent_win_rate = (
            round(recent_wins / recent_count * 100, 2) if recent_count else 0.0
        )
        recent_top3_rate = (
            round(recent_top3 / recent_count * 100, 2) if recent_count else 0.0
        )
        recent_avg_place = (
            round(sum(item["place"] for item in recent_records) / recent_count, 2)
            if recent_count
            else 0.0
        )

        return {
            **summary_rows[0],
            "recent_matches": recent_count,
            "recent_win_rate": recent_win_rate,
            "recent_8": {
                "matches": recent_count,
                "wins": recent_wins,
                "win_rate": recent_win_rate,
                "top3_rate": recent_top3_rate,
                "avg_place": recent_avg_place,
                "records": recent_records,
            },
            "lord_stats": _float_rows(lord_result.mappings().fetchall()),
        }

    async def _fetch_match_players_map(
        self, match_ids: list[str]
    ) -> dict[str, list[dict]]:
        """批量查询指定对局列表的 1-6 名完整阵容明细"""
        players: dict[str, list[dict]] = {match_id: [] for match_id in match_ids}
        if not match_ids:
            return players
        detail_sql = """
            select match_id, final_place, player_name, lord_name
            from fact_match_player
            where match_id in :match_ids
            order by final_place asc, seat asc
        """
        detail_result = await self.session.execute(
            text(detail_sql).bindparams(bindparam("match_ids", expanding=True)),
            {"match_ids": match_ids},
        )
        for row in detail_result.mappings().fetchall():
            players[row["match_id"]].append(
                {
                    "place": int(row["final_place"]),
                    "player": row["player_name"],
                    "lord": row["lord_name"],
                }
            )
        return players

    async def list_player_matches(
        self,
        player_name: str,
        *,
        season: str = "",
        place_filter: str = "all",
        page: int = 1,
        page_size: int = 15,
    ) -> dict:
        """分页查询单个选手在指定赛季的历史对局，并批量附带每场 6 人阵容"""

        target_season = await self.resolve_season(season)
        season_clause = "and fm.season = :season" if target_season else ""
        place_clause = (
            "and fmp.final_place = 1"
            if place_filter == "win"
            else "and fmp.final_place <= 3"
            if place_filter == "top3"
            else ""
        )
        params = {
            "player_name": player_name,
            "season": target_season,
            "limit": page_size,
            "offset": (page - 1) * page_size,
        }

        count_sql = f"""
            select count(*)
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.player_name = :player_name {season_clause} {place_clause}
        """
        total = int((await self.session.execute(text(count_sql), params)).scalar() or 0)

        rows: list[dict] = []
        if total > 0:
            list_sql = f"""
                select
                    fm.match_id,
                    fm.season,
                    fm.match_date,
                    fm.slot_hour,
                    fm.banned_faction,
                    fmp.final_place as place,
                    fmp.lord_name as lord
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                where fmp.player_name = :player_name {season_clause} {place_clause}
                order by fm.match_date desc, fm.slot_hour desc, fm.match_id desc
                limit :limit offset :offset
            """
            result = await self.session.execute(text(list_sql), params)
            raw_rows = result.mappings().fetchall()
            match_ids = [str(row["match_id"]) for row in raw_rows]
            players_map = await self._fetch_match_players_map(match_ids)

            for row in raw_rows:
                match_id = str(row["match_id"])
                rows.append(
                    {
                        "match_id": match_id,
                        "season": str(row["season"] or ""),
                        "match_date": str(row["match_date"])
                        if row["match_date"] is not None
                        else "",
                        "slot_hour": int(row["slot_hour"])
                        if row["slot_hour"] is not None
                        else 0,
                        "banned_faction": row["banned_faction"] or "",
                        "place": int(row["place"]),
                        "lord": str(row["lord"]),
                        "players": players_map.get(match_id, []),
                    }
                )

        return {
            "player": player_name,
            "season": target_season or "all",
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": page * page_size < total,
            "rows": rows,
        }

    async def list_lord_matches(
        self,
        lord_name: str,
        *,
        season: str = "",
        place_filter: str = "all",
        page: int = 1,
        page_size: int = 15,
    ) -> dict:
        """分页查询单个棋手在指定赛季的历史出场对局，并批量附带每场 6 人阵容"""

        target_season = await self.resolve_season(season)
        season_clause = "and fm.season = :season" if target_season else ""
        place_clause = (
            "and fmp.final_place = 1"
            if place_filter == "win"
            else "and fmp.final_place <= 3"
            if place_filter == "top3"
            else ""
        )
        params = {
            "lord_name": lord_name,
            "season": target_season,
            "limit": page_size,
            "offset": (page - 1) * page_size,
        }

        count_sql = f"""
            select count(*)
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.lord_name = :lord_name {season_clause} {place_clause}
        """
        total = int((await self.session.execute(text(count_sql), params)).scalar() or 0)

        rows: list[dict] = []
        if total > 0:
            list_sql = f"""
                select
                    fm.match_id,
                    fm.season,
                    fm.match_date,
                    fm.slot_hour,
                    fm.banned_faction,
                    fmp.final_place as place,
                    fmp.player_name as player,
                    fmp.lord_name as lord
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                where fmp.lord_name = :lord_name {season_clause} {place_clause}
                order by fm.match_date desc, fm.slot_hour desc, fm.match_id desc, fmp.final_place asc
                limit :limit offset :offset
            """
            result = await self.session.execute(text(list_sql), params)
            raw_rows = result.mappings().fetchall()
            match_ids = list(dict.fromkeys(str(row["match_id"]) for row in raw_rows))
            players_map = await self._fetch_match_players_map(match_ids)

            for row in raw_rows:
                match_id = str(row["match_id"])
                rows.append(
                    {
                        "match_id": match_id,
                        "season": str(row["season"] or ""),
                        "match_date": str(row["match_date"])
                        if row["match_date"] is not None
                        else "",
                        "slot_hour": int(row["slot_hour"])
                        if row["slot_hour"] is not None
                        else 0,
                        "banned_faction": row["banned_faction"] or "",
                        "place": int(row["place"]),
                        "player": str(row["player"]),
                        "lord": str(row["lord"]),
                        "players": players_map.get(match_id, []),
                    }
                )

        return {
            "lord": lord_name,
            "season": target_season or "all",
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": page * page_size < total,
            "rows": rows,
        }

    async def list_matches(
        self,
        search: str = "",
        faction: str = "",
        lord: str = "",
        slot_hour: int | None = None,
        match_date: str = "",
        days_offset: int = 0,
        days_limit: int = 7,
        season: str = "",
    ) -> dict:
        """按完整自然日分批查询对局记录：支持按赛季隔离"""

        target_season = await self.resolve_season(season)
        season_condition = "and fact_match.season = :season" if target_season else ""
        search_condition = (
            "and exists (select 1 from fact_match_player fp"
            " where fp.match_id = fact_match.match_id"
            " and instr(fp.player_name, :search) > 0)"
            if search
            else ""
        )
        lord_condition = (
            "and exists (select 1 from fact_match_player fp2"
            " where fp2.match_id = fact_match.match_id"
            " and fp2.lord_name = :lord)"
            if lord
            else ""
        )
        faction_condition = (
            "and fact_match.banned_faction = :faction" if faction else ""
        )
        hour_condition = (
            "and fact_match.slot_hour = :slot_hour" if slot_hour is not None else ""
        )
        date_condition = "and fact_match.match_date = :match_date" if match_date else ""

        base_params = {
            "season": target_season,
            "search": search,
            "faction": faction,
            "lord": lord,
            "slot_hour": slot_hour,
            "match_date": match_date,
        }

        where_without_date = (
            f"where 1 = 1 {season_condition} {search_condition} "
            f"{lord_condition} {faction_condition} {hour_condition}"
        )
        all_dates_sql = f"""
            select fact_match.match_date, count(*) as day_matches
            from fact_match
            {where_without_date}
            group by fact_match.match_date
            order by fact_match.match_date desc
        """
        all_dates_result = await self.session.execute(text(all_dates_sql), base_params)
        available_dates = [
            {"date": str(row[0]), "matches": int(row[1] or 0)}
            for row in all_dates_result.fetchall()
        ]

        target_buckets = (
            [item for item in available_dates if item["date"] == match_date]
            if match_date
            else available_dates
        )
        total_days = len(target_buckets)
        total = sum(item["matches"] for item in target_buckets)

        sliced_buckets = target_buckets[days_offset : days_offset + days_limit]
        selected_dates = [item["date"] for item in sliced_buckets]
        loaded_days = len(sliced_buckets)
        next_offset = days_offset + loaded_days
        remaining_days = max(0, total_days - next_offset)
        remaining_matches = sum(
            item["matches"] for item in target_buckets[next_offset:]
        )

        where = f"{where_without_date} {date_condition}"
        rows: list[dict] = []
        if selected_dates:
            sql = f"""
                select
                    fact_match.match_id,
                    fact_match.season,
                    fact_match.match_date,
                    fact_match.slot_hour,
                    fact_match.banned_faction,
                    max(case when fact_match_player.final_place = 1 then fact_match_player.player_name end) as champion_player,
                    max(case when fact_match_player.final_place = 1 then fact_match_player.lord_name end) as champion_lord
                from fact_match
                left join fact_match_player on fact_match_player.match_id = fact_match.match_id
                {where}
                and fact_match.match_date in :selected_dates
                group by
                    fact_match.match_id,
                    fact_match.season,
                    fact_match.match_date,
                    fact_match.slot_hour,
                    fact_match.banned_faction
                order by fact_match.match_date desc, fact_match.slot_hour desc, fact_match.match_id desc
            """
            result = await self.session.execute(
                text(sql).bindparams(bindparam("selected_dates", expanding=True)),
                {**base_params, "selected_dates": selected_dates},
            )
            rows = _float_rows(result.mappings().fetchall())

        match_ids = [row["match_id"] for row in rows]
        players = await self._fetch_match_players_map(match_ids)

        for row in rows:
            row["players"] = players[row["match_id"]]
            row["match_date"] = str(row["match_date"])
            row["slot_hour"] = (
                int(row["slot_hour"]) if row["slot_hour"] is not None else 0
            )

        faction_result = await self.session.execute(
            text("select faction_name from dim_faction order by faction_name")
        )
        factions = [row[0] for row in faction_result.fetchall()]

        lord_list_result = await self.session.execute(
            text("select lord_name from dim_lord order by lord_name")
        )
        lords = [row[0] for row in lord_list_result.fetchall()]

        hours_where = "where season = :season" if target_season else ""
        hours_result = await self.session.execute(
            text(
                f"select distinct slot_hour from fact_match {hours_where} order by slot_hour desc"
            ),
            {"season": target_season},
        )
        hours = [int(row[0]) for row in hours_result.fetchall() if row[0] is not None]

        return {
            "rows": rows,
            "total": total,
            "total_days": total_days,
            "loaded_days": loaded_days,
            "remaining_days": remaining_days,
            "remaining_matches": remaining_matches,
            "factions": factions,
            "lords": lords,
            "hours": hours,
            "dates": available_dates,
            "season": target_season or "all",
        }

    async def get_overview(self, season: str = "") -> dict:
        """查询指定赛季或全赛季概况：总对局数、选手数、棋手数与最新对局日期"""

        target_season = await self.resolve_season(season)
        fm_where = "where season = :season" if target_season else ""
        fmp_where = "where fm.season = :season" if target_season else ""

        sql = f"""
            select
                (select count(*) from fact_match {fm_where}) as matches,
                (
                    select count(distinct fmp.player_name)
                    from fact_match_player fmp
                    inner join fact_match fm on fm.match_id = fmp.match_id
                    {fmp_where}
                ) as players,
                (select count(*) from dim_lord where is_enabled = 1) as lords,
                (select max(match_date) from fact_match {fm_where}) as latest_date
        """
        result = await self.session.execute(text(sql), {"season": target_season})
        row = result.mappings().fetchone()
        if not row:
            return {
                "season": target_season or "all",
                "matches": 0,
                "players": 0,
                "lords": 0,
                "latest_date": None,
            }
        return {
            "season": target_season or "all",
            "matches": int(row["matches"] or 0),
            "players": int(row["players"] or 0),
            "lords": int(row["lords"] or 0),
            "latest_date": str(row["latest_date"])
            if row["latest_date"] is not None
            else None,
        }

    async def get_lord(self, lord_name: str, season: str = "") -> dict | None:
        """查询单个棋手在指定赛季的总指标及各选手使用该棋手的表现明细"""

        target_season = await self.resolve_season(season)
        season_clause = "and fm.season = :season" if target_season else ""
        params = {"lord_name": lord_name, "season": target_season}

        summary_sql = f"""
            with season_entries as (
                select fmp.match_id, fmp.lord_name, fmp.final_place
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                where fmp.lord_name = :lord_name {season_clause}
            )
            select
                dim_lord.lord_name as lord,
                count(se.match_id) as matches,
                coalesce(sum(se.final_place = 1), 0) as wins,
                coalesce(
                    round(sum(se.final_place = 1) / nullif(count(se.match_id), 0) * 100, 2),
                    0
                ) as win_rate,
                coalesce(
                    round(sum(se.final_place <= 3) / nullif(count(se.match_id), 0) * 100, 2),
                    0
                ) as top3_rate,
                coalesce(round(avg(se.final_place), 2), 0) as avg_place
            from dim_lord
            left join season_entries se on se.lord_name = dim_lord.lord_name
            where dim_lord.lord_name = :lord_name
            group by dim_lord.lord_name
        """
        summary_result = await self.session.execute(text(summary_sql), params)
        summary_rows = _float_rows(summary_result.mappings().fetchall())
        if not summary_rows:
            return None

        players_sql = f"""
            select
                fmp.player_name as player,
                count(*) as matches,
                sum(fmp.final_place = 1) as wins,
                round(sum(fmp.final_place = 1) / count(*) * 100, 2) as win_rate,
                round(sum(fmp.final_place <= 3) / count(*) * 100, 2) as top3_rate,
                round(avg(fmp.final_place), 2) as avg_place
            from fact_match_player fmp
            inner join fact_match fm on fm.match_id = fmp.match_id
            where fmp.lord_name = :lord_name {season_clause}
            group by fmp.player_name
            order by matches desc, win_rate desc
        """
        players_result = await self.session.execute(text(players_sql), params)

        return {
            **summary_rows[0],
            "player_stats": _float_rows(players_result.mappings().fetchall()),
        }

    async def get_dashboard(self, season: str = "") -> dict:
        """查询数据大盘在指定赛季下的聚合数据：概况、禁用阵营分布、火热选手与棋手榜"""

        target_season = await self.resolve_season(season)
        overview = await self.get_overview(season=season)

        faction_join_season = "and fact_match.season = :season" if target_season else ""
        faction_sql = f"""
            select
                dim_faction.faction_name as faction,
                count(fact_match.match_id) as matches
            from dim_faction
            left join fact_match
                on fact_match.banned_faction = dim_faction.faction_name
                {faction_join_season}
            group by dim_faction.faction_name
            order by matches desc, dim_faction.faction_name asc
        """
        faction_result = await self.session.execute(
            text(faction_sql), {"season": target_season}
        )
        banned_factions = [
            {
                "faction": row["faction"],
                "matches": int(row["matches"] or 0),
            }
            for row in faction_result.mappings().fetchall()
        ]

        hot_where = "where fm.season = :season" if target_season else ""
        hot_sql = f"""
            with ranked as (
                select
                    fmp.player_name,
                    fmp.final_place,
                    row_number() over (
                        partition by fmp.player_name
                        order by fm.match_date desc, fm.slot_hour desc, fm.match_id desc
                    ) as rn
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                {hot_where}
            )
            select
                player_name as player,
                count(*) as matches,
                round(sum(final_place = 1) / count(*) * 100, 2) as win_rate,
                sum(case when rn <= 8 then 1 else 0 end) as recent_matches,
                round(
                    sum(case when rn <= 8 and final_place = 1 then 1 else 0 end)
                    / sum(case when rn <= 8 then 1 else 0 end) * 100,
                    2
                ) as recent_win_rate
            from ranked
            group by player_name
            having matches >= 5
            order by recent_win_rate desc, win_rate desc, matches desc
            limit 8
        """
        hot_result = await self.session.execute(
            text(hot_sql), {"season": target_season}
        )
        hot_players = _float_rows(hot_result.mappings().fetchall())
        lords = await self.list_lords(season=season)

        return {
            "overview": overview,
            "banned_factions": banned_factions,
            "hot_players": hot_players,
            "lords": lords,
        }

    async def list_lords(self, season: str = "") -> list[dict]:
        """查询指定赛季或全赛季全部棋手的胜率榜，按吃鸡率降序返回"""

        target_season = await self.resolve_season(season)
        season_where = "where fm.season = :season" if target_season else ""
        sql = f"""
            with season_entries as (
                select fmp.match_id, fmp.lord_name, fmp.final_place
                from fact_match_player fmp
                inner join fact_match fm on fm.match_id = fmp.match_id
                {season_where}
            )
            select
                dim_lord.lord_name as lord,
                count(se.match_id) as matches,
                coalesce(sum(se.final_place = 1), 0) as wins,
                coalesce(
                    round(sum(se.final_place = 1) / nullif(count(se.match_id), 0) * 100, 2),
                    0
                ) as win_rate,
                coalesce(
                    round(sum(se.final_place <= 3) / nullif(count(se.match_id), 0) * 100, 2),
                    0
                ) as top3_rate,
                coalesce(round(avg(se.final_place), 2), 0) as avg_place
            from dim_lord
            left join season_entries se on se.lord_name = dim_lord.lord_name
            where (dim_lord.is_enabled = 1 or se.match_id is not null)
            group by dim_lord.lord_name
            order by win_rate desc, matches desc
        """
        result = await self.session.execute(text(sql), {"season": target_season})
        return _float_rows(result.mappings().fetchall())
