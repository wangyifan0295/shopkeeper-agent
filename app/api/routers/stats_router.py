"""
数据统计只读接口路由

为前端数据页面提供固定口径的多赛季聚合统计：赛季列表、概况、数据大盘、
选手榜（服务端分页 / 筛选 / 排序）、选手详情、棋手榜、棋手详情与对局记录。
所有接口统一支持可选查询参数 `season`（如 S1、S2、all），留空默认返回当前主赛季。
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import get_dw_stats_repository
from app.repositories.mysql.dw.dw_stats_repository import DWStatsRepository

stats_router = APIRouter()

SeasonQuery = Annotated[
    str,
    Query(description="赛季编码（如 S1、S2、all），留空默认当前赛季"),
]


@stats_router.get("/api/stats/seasons")
async def list_seasons_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
):
    """返回全部配置的赛季列表、各赛季场次及默认当前赛季标识"""

    return await stats_repository.list_seasons()


@stats_router.get("/api/stats/players")
async def list_players_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
    search: Annotated[str, Query(description="选手名模糊搜索")] = "",
    min_matches: Annotated[int, Query(ge=0, description="场次下限")] = 0,
    sort_by: Literal[
        "matches", "win_rate", "recent_win_rate", "top3_rate", "avg_place"
    ] = "matches",
    order: Literal["asc", "desc"] = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """分页返回选手榜：筛选、排序、分页全部在服务端完成"""

    return await stats_repository.list_players(
        search=search.strip(),
        min_matches=min_matches,
        sort_by=sort_by,
        order=order,
        page=page,
        page_size=page_size,
        season=season,
    )


@stats_router.get("/api/stats/players/{player_name}")
async def get_player_handler(
    player_name: str,
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
):
    """返回单个选手在指定赛季的总指标和分棋手胜率明细"""

    detail = await stats_repository.get_player(player_name, season=season)
    if detail is None:
        raise HTTPException(status_code=404, detail="未找到该选手")
    return detail


@stats_router.get("/api/stats/players/{player_name}/matches")
async def list_player_matches_handler(
    player_name: str,
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
    place_filter: Annotated[
        Literal["all", "win", "top3"],
        Query(description="名次筛选：all=全部 / win=仅吃鸡 / top3=前三"),
    ] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 15,
):
    """分页返回指定选手的历史对局及同场 6 人阵容，供选手详情原地弹窗查看"""

    return await stats_repository.list_player_matches(
        player_name,
        season=season,
        place_filter=place_filter,
        page=page,
        page_size=page_size,
    )


@stats_router.get("/api/stats/overview")
async def get_overview_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
):
    """返回指定赛季或全赛季概况：总对局数、选手数、棋手数与最新对局日期"""

    return await stats_repository.get_overview(season=season)


@stats_router.get("/api/stats/dashboard")
async def get_dashboard_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
):
    """返回数据大盘聚合数据：概况、禁用阵营分布、火热选手与棋手榜"""

    return await stats_repository.get_dashboard(season=season)


@stats_router.get("/api/stats/matches")
async def list_matches_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
    search: Annotated[str, Query(description="选手名模糊搜索")] = "",
    faction: Annotated[str, Query(description="禁用阵营")] = "",
    lord: Annotated[str, Query(description="出场棋手")] = "",
    slot_hour: Annotated[
        int | None, Query(ge=0, le=23, description="对局小时（0-23）")
    ] = None,
    match_date: Annotated[str, Query(description="对局日期（YYYY-MM-DD）")] = "",
    days_offset: Annotated[int, Query(ge=0)] = 0,
    days_limit: Annotated[int, Query(ge=1, le=30)] = 7,
):
    """按完整比赛日分批返回对局记录：保证同一天不被拆断，并附筛选项真值"""

    return await stats_repository.list_matches(
        search=search.strip(),
        faction=faction.strip(),
        lord=lord.strip(),
        slot_hour=slot_hour,
        match_date=match_date.strip(),
        days_offset=days_offset,
        days_limit=days_limit,
        season=season,
    )


@stats_router.get("/api/stats/lords")
async def list_lords_handler(
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
):
    """返回全部棋手的胜率榜（全量，按吃鸡率降序）"""

    return {"rows": await stats_repository.list_lords(season=season)}


@stats_router.get("/api/stats/lords/{lord_name}")
async def get_lord_handler(
    lord_name: str,
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
):
    """返回单个棋手的总指标和各选手使用该棋手的胜率明细"""

    detail = await stats_repository.get_lord(lord_name, season=season)
    if detail is None:
        raise HTTPException(status_code=404, detail="未找到该棋手")
    return detail


@stats_router.get("/api/stats/lords/{lord_name}/matches")
async def list_lord_matches_handler(
    lord_name: str,
    stats_repository: Annotated[DWStatsRepository, Depends(get_dw_stats_repository)],
    season: SeasonQuery = "",
    place_filter: Annotated[
        Literal["all", "win", "top3"],
        Query(description="名次筛选：all=全部 / win=仅吃鸡 / top3=前三"),
    ] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 15,
):
    """分页返回指定棋手的历史出场对局及同场 6 人阵容，供棋手详情原地弹窗查看"""

    return await stats_repository.list_lord_matches(
        lord_name,
        season=season,
        place_filter=place_filter,
        page=page,
        page_size=page_size,
    )
