"""
FastAPI 依赖组装

集中声明 API 层需要的依赖函数，把 Session 和 Repository
按职责组装起来。路由层只通过 Depends 声明自己需要什么对象，具体创建细节
都收敛在这里，避免 HTTP 处理函数直接感知底层基础设施。
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.mysql_client_manager import dw_mysql_client_manager
from app.repositories.mysql.dw.dw_predict_repository import DWPredictRepository
from app.repositories.mysql.dw.dw_stats_repository import DWStatsRepository


async def get_dw_session():
    """创建一次请求内使用的数仓只读 Session"""

    # yield 之后的清理逻辑由 async with 负责，FastAPI 会在请求结束后继续执行退出流程
    async with dw_mysql_client_manager.session_factory() as dw_session:
        yield dw_session


async def get_dw_stats_repository(
    session: Annotated[AsyncSession, Depends(get_dw_session)],
) -> DWStatsRepository:
    """基于请求级数仓 Session 创建统计仓储"""

    return DWStatsRepository(session)


async def get_dw_predict_repository(
    session: Annotated[AsyncSession, Depends(get_dw_session)],
) -> DWPredictRepository:
    """基于请求级数仓 Session 创建胜率预测仓储"""

    return DWPredictRepository(session)
