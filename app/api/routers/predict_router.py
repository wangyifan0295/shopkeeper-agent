"""
胜率预测接口路由

面向前端独立「胜率预测」视图提供四个接口（支持多赛季 S1 / S2 / all 隔离）：
- GET  /api/predict/options：返回现役禁用阵营、棋手目录、选手快速搜索索引与最近对局
- POST /api/predict/match  ：毫秒级返回 6 人吃鸡率、前三率、预期名次与 6 维归因
- POST /api/predict/explain：按需调用 LLM，基于量化预测结果生成简短赛前点评
- GET  /api/predict/foxminer-live：代理 foxminer 实时接口，返回当前场次名单供一键回填
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from app.api.dependencies import get_dw_predict_repository
from app.repositories.mysql.dw.dw_predict_repository import DWPredictRepository
from app.services.foxminer_client import FoxminerClientError
from app.services.foxminer_live_service import fetch_live_snapshot
from app.services.winrate_predict_service import winrate_predict_service

predict_router = APIRouter()


class SeatInput(BaseModel):
    seat: int = Field(ge=1, le=6, description="座位号 1-6")
    player: str = Field(min_length=1, max_length=50, description="参赛选手昵称")
    lord: str = Field(min_length=1, max_length=20, description="本局所选棋手")

    @field_validator("player", "lord")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("不能为空")
        return cleaned


class PredictMatchRequest(BaseModel):
    season: str = Field(
        default="",
        max_length=16,
        description="赛季编码（如 S1、S2、all），留空默认当前赛季",
    )
    banned_faction: str = Field(
        default="", max_length=20, description="禁用阵营，留空表示未禁用"
    )
    before_match_id: str | None = Field(
        default=None,
        max_length=32,
        description="可选：复盘历史对局时传入该场编号，自动回退到开赛前快照避免未来数据泄漏",
    )
    seats: list[SeatInput] = Field(
        min_length=6, max_length=6, description="6 个席位的选手与棋手"
    )

    @field_validator("seats")
    @classmethod
    def validate_unique_players(cls, seats: list[SeatInput]) -> list[SeatInput]:
        names = [item.player for item in seats]
        if len(set(names)) != 6:
            raise ValueError("同一局的 6 位参赛选手不能重复")
        return seats


@predict_router.get("/api/predict/options")
async def get_predict_options_handler(
    predict_repository: Annotated[
        DWPredictRepository, Depends(get_dw_predict_repository)
    ],
    season: Annotated[str, Query(description="赛季编码（如 S1、S2、all）")] = "",
):
    """返回选人所需的阵营、棋手、全量选手轻量索引、最近历史对局与模型摘要"""

    return await winrate_predict_service.get_options(predict_repository, season=season)


@predict_router.post("/api/predict/match")
async def predict_match_handler(
    payload: PredictMatchRequest,
    predict_repository: Annotated[
        DWPredictRepository, Depends(get_dw_predict_repository)
    ],
):
    """预测一场 6 人对局的吃鸡率、前三率、名次分布与归因拆解"""

    return await winrate_predict_service.predict_match(
        repository=predict_repository,
        banned_faction=payload.banned_faction,
        seats=[seat.model_dump() for seat in payload.seats],
        before_match_id=payload.before_match_id,
        season=payload.season,
    )


@predict_router.post("/api/predict/explain")
async def explain_prediction_handler(
    payload: PredictMatchRequest,
    predict_repository: Annotated[
        DWPredictRepository, Depends(get_dw_predict_repository)
    ],
):
    """按需调用大模型，基于量化预测结果输出赛前点评"""

    try:
        return await winrate_predict_service.explain_prediction(
            repository=predict_repository,
            banned_faction=payload.banned_faction,
            seats=[seat.model_dump() for seat in payload.seats],
            before_match_id=payload.before_match_id,
            season=payload.season,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"AI 赛前点评生成失败：{exc}"
        ) from exc


@predict_router.get("/api/predict/foxminer-live")
async def get_foxminer_live_handler():
    """代理 foxminer 实时接口，返回当前场次 6 席名单供预测表单一键回填

    浏览器跨域直连外部站点会被拦，统一走后端代理；只透传归一化后的
    选手名 / 棋手 / 禁用阵营，不带任何倍率类字段。选手名在服务层按
    admin.player_alias_map 做逐字符精确转换（曾用名 -> 标准名）。
    """

    try:
        return await fetch_live_snapshot()
    except FoxminerClientError as exc:
        raise HTTPException(status_code=502, detail=f"实时数据源异常：{exc}") from exc
