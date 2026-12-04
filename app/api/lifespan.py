"""
FastAPI 应用生命周期管理

负责在服务启动时初始化外部客户端，在服务关闭时释放连接资源。
这些客户端是应用级资源，适合在 lifespan 中创建一次并复用，而不是每个请求
重复初始化。
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.clients.embedding_client_manager import embedding_client_manager
from app.clients.es_client_manager import es_client_manager
from app.clients.mysql_client_manager import (
    admin_dw_mysql_client_manager,
    admin_mysql_client_manager,
    dw_mysql_client_manager,
    meta_mysql_client_manager,
)
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.conf.admin_security_config import load_admin_security_config
from app.core.log import logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    """管理应用启动和关闭两个阶段的外部资源"""

    # 启动阶段：先建立各类外部服务客户端，后续依赖函数会从 manager 中取已初始化对象
    qdrant_client_manager.init()
    embedding_client_manager.init()
    es_client_manager.init()
    meta_mysql_client_manager.init()
    dw_mysql_client_manager.init()
    admin_dw_mysql_client_manager.init()
    admin_mysql_client_manager.init()

    # 管理端 Fail-Closed 自检：安全配置缺失或格式非法时明确告警，
    # require_admin 守卫会拒绝放行任何 /api/admin/* 请求
    if load_admin_security_config() is None:
        logger.warning(
            "管理端安全配置未就绪（.env.admin 缺少合法的 ADMIN_USERNAME / "
            "ADMIN_PASSWORD_HASH / ADMIN_JWT_SECRET），全部 /api/admin/* 接口将拒绝服务"
        )

    # yield 之前是启动逻辑，yield 之后是关闭逻辑；中间阶段由 FastAPI 正常处理请求
    yield

    # 关闭阶段：按应用级资源统一释放连接，避免进程退出前留下未关闭的网络连接
    await qdrant_client_manager.close()
    await es_client_manager.close()
    await meta_mysql_client_manager.close()
    await dw_mysql_client_manager.close()
    await admin_dw_mysql_client_manager.close()
    await admin_mysql_client_manager.close()
