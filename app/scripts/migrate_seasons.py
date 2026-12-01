"""
数仓多赛季无损迁移与赛季时间分界配置脚本

功能：
1. 默认无损升级：创建 dim_season 赛季维表，初始化 S1（当前激活）与 S2（待开启预留），
   为现有 fact_match 原地补充 season 列与 idx_season_date 索引，并按赛季时间区间回填存量对局（绝不改动已入库玩家昵称）。
2. 定档新赛季开赛时间（例如定档 S2 从某时间开启）：
   uv run python -m app.scripts.migrate_seasons --season S2 --start "2026-12-15 18:00:00" --current
   将自动把前序赛季的 end_time 封口至该时间点、更新 S2 起始时间并切换默认赛季，同时重算已有对局的赛季归属。
"""

import argparse
import asyncio
from datetime import datetime

from sqlalchemy import text

from app.clients.mysql_client_manager import admin_dw_mysql_client_manager

DEFAULT_SEASONS = [
    {
        "season_code": "S1",
        "season_name": "S1 赛季",
        "start_time": datetime(2026, 10, 1, 0, 0, 0),
        "end_time": None,
        "is_current": 1,
        "sort_order": 1,
    },
    {
        "season_code": "S2",
        "season_name": "S2 赛季",
        "start_time": datetime(2099, 1, 1, 0, 0, 0),
        "end_time": None,
        "is_current": 0,
        "sort_order": 2,
    },
]


def parse_local_time(raw: str) -> datetime:
    """支持 YYYY-MM-DD 或 YYYY-MM-DD HH:MM(:SS) 格式"""
    cleaned = raw.strip()
    if len(cleaned) == 10:
        cleaned = f"{cleaned} 00:00:00"
    elif len(cleaned) == 16:
        cleaned = f"{cleaned}:00"
    return datetime.fromisoformat(cleaned)


async def ensure_season_schema(conn) -> None:
    """幂等创建 dim_season 并为 fact_match 补充 season 字段与联合索引"""
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS dim_season (
                season_code VARCHAR(16) PRIMARY KEY COMMENT '赛季编码，如：S1、S2',
                season_name VARCHAR(50) NOT NULL COMMENT '赛季名称，如：S1 赛季、S2 赛季',
                start_time  DATETIME    NOT NULL COMMENT '赛季开始时间（本地时区，含）',
                end_time    DATETIME    NULL     COMMENT '赛季结束时间（本地时区，不含）；NULL 表示未封顶/进行中',
                is_current  TINYINT     NOT NULL DEFAULT 0 COMMENT '是否为默认当前赛季：1=是，0=否',
                sort_order  INT         NOT NULL DEFAULT 1 COMMENT '前端展示排序权重，越小越靠前'
            )
            """
        )
    )

    await conn.execute(
        text(
            """
            INSERT IGNORE INTO dim_season
                (season_code, season_name, start_time, end_time, is_current, sort_order)
            VALUES
                (:season_code, :season_name, :start_time, :end_time, :is_current, :sort_order)
            """
        ),
        DEFAULT_SEASONS,
    )

    col_check = await conn.execute(
        text(
            """
            SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'fact_match'
              AND COLUMN_NAME = 'season'
            """
        )
    )
    if (col_check.scalar() or 0) == 0:
        await conn.execute(
            text(
                """
                ALTER TABLE fact_match
                ADD COLUMN season VARCHAR(16) NOT NULL DEFAULT 'S1'
                COMMENT '所属赛季编码，如 S1、S2，关联 dim_season.season_code'
                AFTER match_id
                """
            )
        )

    idx_check = await conn.execute(
        text(
            """
            SELECT COUNT(*) FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'fact_match'
              AND INDEX_NAME = 'idx_season_date'
            """
        )
    )
    if (idx_check.scalar() or 0) == 0:
        await conn.execute(
            text("CREATE INDEX idx_season_date ON fact_match (season, match_date)")
        )


async def recompute_match_seasons(conn) -> dict[str, int]:
    """根据 dim_season 的 [start_time, end_time) 时间窗口，重算全部存量对局所属赛季"""
    seasons_res = await conn.execute(
        text(
            """
            SELECT season_code, start_time, end_time
            FROM dim_season
            ORDER BY start_time DESC, sort_order DESC
            """
        )
    )
    seasons = [dict(row) for row in seasons_res.mappings().fetchall()]
    if not seasons:
        return {}

    matches_res = await conn.execute(
        text("SELECT match_id, match_date, slot_hour, season FROM fact_match")
    )
    updates: list[dict] = []
    counts: dict[str, int] = {s["season_code"]: 0 for s in seasons}

    for row in matches_res.mappings().fetchall():
        m_date = row["match_date"]
        m_hour = int(row["slot_hour"] or 0)
        match_dt = datetime(m_date.year, m_date.month, m_date.day, m_hour, 0, 0)

        matched_code = "S1"
        for s in seasons:
            start_dt: datetime = s["start_time"]
            end_dt: datetime | None = s["end_time"]
            if match_dt >= start_dt and (end_dt is None or match_dt < end_dt):
                matched_code = s["season_code"]
                break

        counts[matched_code] = counts.get(matched_code, 0) + 1
        if row["season"] != matched_code:
            updates.append({"match_id": row["match_id"], "season": matched_code})

    if updates:
        await conn.execute(
            text("UPDATE fact_match SET season = :season WHERE match_id = :match_id"),
            updates,
        )
    return counts


async def run_migration(
    season_code: str | None = None,
    season_name: str | None = None,
    start_str: str | None = None,
    end_str: str | None = None,
    set_current: bool = False,
) -> None:
    admin_dw_mysql_client_manager.init()
    try:
        async with admin_dw_mysql_client_manager.engine.begin() as conn:
            await ensure_season_schema(conn)

            if season_code:
                code = season_code.strip().upper()
                existing_res = await conn.execute(
                    text("SELECT * FROM dim_season WHERE season_code = :code"),
                    {"code": code},
                )
                existing = existing_res.mappings().fetchone()
                start_dt = (
                    parse_local_time(start_str)
                    if start_str
                    else (existing["start_time"] if existing else datetime.now())
                )
                end_dt = (
                    parse_local_time(end_str)
                    if end_str
                    else (existing["end_time"] if existing else None)
                )
                name = season_name or (
                    existing["season_name"] if existing else f"{code} 赛季"
                )
                sort_order = (
                    existing["sort_order"]
                    if existing
                    else (
                        int(code[1:])
                        if code.startswith("S") and code[1:].isdigit()
                        else 99
                    )
                )

                # 若更新了新赛季开启时间，自动将早于它的未封口前序赛季 end_time 收口到该时间点
                if start_str:
                    await conn.execute(
                        text(
                            """
                            UPDATE dim_season
                            SET end_time = :new_start
                            WHERE season_code != :code
                              AND start_time < :new_start
                              AND (end_time IS NULL OR end_time > :new_start)
                            """
                        ),
                        {"new_start": start_dt, "code": code},
                    )

                if existing:
                    await conn.execute(
                        text(
                            """
                            UPDATE dim_season
                            SET season_name = :name,
                                start_time = :start_time,
                                end_time = :end_time
                            WHERE season_code = :code
                            """
                        ),
                        {
                            "code": code,
                            "name": name,
                            "start_time": start_dt,
                            "end_time": end_dt,
                        },
                    )
                else:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO dim_season
                                (season_code, season_name, start_time, end_time, is_current, sort_order)
                            VALUES
                                (:code, :name, :start_time, :end_time, 0, :sort_order)
                            """
                        ),
                        {
                            "code": code,
                            "name": name,
                            "start_time": start_dt,
                            "end_time": end_dt,
                            "sort_order": sort_order,
                        },
                    )

                if set_current:
                    await conn.execute(text("UPDATE dim_season SET is_current = 0"))
                    await conn.execute(
                        text(
                            "UPDATE dim_season SET is_current = 1 WHERE season_code = :code"
                        ),
                        {"code": code},
                    )

            counts = await recompute_match_seasons(conn)
            summary_rows = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT season_code, season_name, start_time, end_time, is_current
                        FROM dim_season
                        ORDER BY sort_order ASC, season_code ASC
                        """
                        )
                    )
                )
                .mappings()
                .fetchall()
            )
    finally:
        await admin_dw_mysql_client_manager.close()

    print("多赛季表结构就绪，当前各赛季配置与对局统计：")
    for row in summary_rows:
        code = row["season_code"]
        flag = " [默认当前]" if row["is_current"] else ""
        end_label = str(row["end_time"]) if row["end_time"] else "至今/未封顶"
        print(
            f"  - {code} ({row['season_name']}): {row['start_time']} ~ {end_label}"
            f" | 对局数: {counts.get(code, 0)} 场{flag}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="无损迁移多赛季表结构及配置赛季开赛时间点"
    )
    parser.add_argument("--season", help="可选：要新增或修改的赛季编码，如 S2")
    parser.add_argument("--name", help="可选：赛季展示名称，如 'S2 赛季'")
    parser.add_argument(
        "--start",
        help="可选：该赛季开赛时间（本地时区），如 '2026-12-15 18:00:00' 或 '2026-12-15'",
    )
    parser.add_argument("--end", help="可选：该赛季结束时间（本地时区）")
    parser.add_argument(
        "--current",
        action="store_true",
        help="将该赛季设为前端默认展示的当前赛季",
    )
    args = parser.parse_args()

    asyncio.run(
        run_migration(
            season_code=args.season,
            season_name=args.name,
            start_str=args.start,
            end_str=args.end,
            set_current=args.current,
        )
    )


if __name__ == "__main__":
    main()
