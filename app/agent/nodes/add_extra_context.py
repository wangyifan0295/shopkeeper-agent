"""
额外上下文补全节点

负责在 SQL 生成前补齐不来自召回结果、但模型必须知道的运行环境信息：
包括当前日期、数据库方言/版本，以及工作台当前选定的赛季视角（S1 / S2 / 全部赛季）。
当处于单赛季视角时，自动确保 fact_match(match_id, season) 字段存在于候选表上下文中，
防止前置表裁剪节点误删赛季过滤所需字段。
"""

from datetime import date

from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import (
    ColumnInfoState,
    DataAgentState,
    DateInfoState,
    DBInfoState,
    TableInfoState,
)
from app.core.log import logger


def _ensure_season_columns_in_tables(
    table_infos: list[TableInfoState],
) -> list[TableInfoState]:
    """确保单赛季过滤所需的 fact_match.match_id 与 fact_match.season 存在于表结构上下文中"""
    has_fact_player = any(t["name"] == "fact_match_player" for t in table_infos)
    fact_match_table = next((t for t in table_infos if t["name"] == "fact_match"), None)

    if not has_fact_player and fact_match_table is None:
        return table_infos

    required_cols: list[ColumnInfoState] = [
        ColumnInfoState(
            name="match_id",
            type="varchar(20)",
            role="primary_key",
            examples=[],
            description="对局编号，与 fact_match_player.match_id 关联",
            alias=["对局编号", "对局ID"],
        ),
        ColumnInfoState(
            name="season",
            type="varchar(16)",
            role="foreign_key",
            examples=["S1", "S2"],
            description="所属赛季编码，如 S1、S2",
            alias=["赛季", "所属赛季"],
        ),
    ]

    updated: list[TableInfoState] = []
    for t in table_infos:
        if t["name"] != "fact_match":
            updated.append(t)
            continue
        existing_names = {c["name"] for c in t["columns"]}
        merged_cols = list(t["columns"])
        for req in required_cols:
            if req["name"] not in existing_names:
                merged_cols.append(req)
        updated.append(
            TableInfoState(
                name=t["name"],
                role=t["role"],
                description=t["description"],
                columns=merged_cols,
            )
        )

    if fact_match_table is None:
        updated.append(
            TableInfoState(
                name="fact_match",
                role="fact",
                description="对局事实表，通过 match_id 与 fact_match_player 关联，包含对局所属赛季 season 字段。",
                columns=required_cols,
            )
        )
    return updated


async def add_extra_context(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """补齐 SQL 生成所需的日期、数据库环境和当前赛季口径信息"""

    writer = runtime.stream_writer
    step = "添加额外上下文"
    writer({"type": "progress", "step": step, "status": "running"})
    try:
        dw_mysql_repository = runtime.context["dw_mysql_repository"]

        today = date.today()
        date_str = today.strftime("%Y-%m-%d")
        weekday = today.strftime("%A")
        quarter = f"Q{(today.month - 1) // 3 + 1}"
        date_info = DateInfoState(date=date_str, weekday=weekday, quarter=quarter)

        db = await dw_mysql_repository.get_db_info()
        db_info = DBInfoState(**db)

        raw_season = (state.get("season") or "").strip()
        if not raw_season:
            raw_season = await dw_mysql_repository.get_current_season()

        table_infos = list(state.get("table_infos") or [])
        if raw_season.lower() == "all":
            season_info = (
                "当前工作台处于【全部赛季（生涯汇总）】视角："
                "除非用户在问题中明确指定某个赛季（如 S1、S2），否则查询跨赛季全量数据，不添加 season 过滤条件。"
            )
        else:
            season_code = raw_season.upper()
            season_info = (
                f"当前工作台处于【{season_code} 赛季】视角："
                f"除非用户在问题中明确要求查询其他赛季、跨赛季对比或全部/生涯总数据，"
                f"否则查询 fact_match 或 fact_match_player 时必须默认关联并加上 fact_match.season = '{season_code}' 过滤条件。"
            )
            table_infos = _ensure_season_columns_in_tables(table_infos)

        logger.info(f"数据库信息：{db_info}")
        logger.info(f"日期信息：{date_info}")
        logger.info(f"赛季上下文：{season_info}")

        writer({"type": "progress", "step": step, "status": "success"})
        return {
            "date_info": date_info,
            "db_info": db_info,
            "season_info": season_info,
            "table_infos": table_infos,
        }

    except Exception as e:
        logger.error(f"{step} failed: {e}")
        writer({"type": "progress", "step": step, "status": "error"})
        raise
