"""
管理端依赖组装

集中声明 /api/admin/* 需要的依赖：管理端专用数据库 Session、
JWT + CSRF 双重校验守卫、slowapi 登录限流器与审计仓储。
路由层只通过 Depends 声明自己需要什么对象，具体创建细节收敛在这里，
与公开路由的 app/api/dependencies.py 完全隔离：管理端连接池绝不外借。
二期新增：选手映射仓储、采集暂存仓储、采集编排服务与知识库运维服务装配。
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_value_es_repository as _public_value_es_repository,
)
from app.clients.mysql_client_manager import (
    admin_dw_mysql_client_manager,
    admin_mysql_client_manager,
    dw_mysql_client_manager,
    meta_mysql_client_manager,
)
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.admin.admin_alias_repository import AdminAliasRepository
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.repositories.mysql.admin.admin_ingest_repository import AdminIngestRepository
from app.repositories.mysql.dw.dw_admin_repository import DWAdminRepository
from app.services.admin_auth_service import (
    SESSION_COOKIE_NAME,
    AdminAuthError,
    admin_auth_service,
)
from app.services.admin_dw_service import AdminAuthContext, AdminDWService
from app.services.admin_ingest_service import AdminIngestService
from app.services.admin_knowledge_service import (
    META_CONFIG_PATH,
    AdminKnowledgeService,
)


async def get_admin_dw_session():
    """创建一次请求内使用的管理端 dw 读写 Session（admin_rw 账号）"""
    async with admin_dw_mysql_client_manager.session_factory() as session:
        yield session


async def get_admin_session():
    """创建一次请求内使用的管理审计库 Session（独立 admin 库）"""
    async with admin_mysql_client_manager.session_factory() as session:
        yield session


async def get_admin_dw_repository(
    session: Annotated[AsyncSession, Depends(get_admin_dw_session)],
) -> DWAdminRepository:
    """基于请求级管理 Session 创建维表与对局读写仓储"""
    return DWAdminRepository(session)


async def get_admin_audit_repository(
    session: Annotated[AsyncSession, Depends(get_admin_session)],
) -> AdminAuditRepository:
    """基于请求级管理 Session 创建审计仓储"""
    return AdminAuditRepository(session)


async def get_admin_alias_repository(
    session: Annotated[AsyncSession, Depends(get_admin_session)],
) -> AdminAliasRepository:
    """基于请求级管理 Session 创建选手曾用名映射仓储"""
    return AdminAliasRepository(session)


async def get_admin_ingest_repository(
    session: Annotated[AsyncSession, Depends(get_admin_session)],
) -> AdminIngestRepository:
    """基于请求级管理 Session 创建采集待审暂存仓储"""
    return AdminIngestRepository(session)


# 网关速率限制器：保护登录接口免遭脚本爆破（内存存储，单进程场景够用）
limiter = Limiter(key_func=get_remote_address)


async def require_admin(request: Request) -> AdminAuthContext:
    """管理端统一守卫：校验 HttpOnly Cookie JWT，写方法再校验 CSRF 头"""

    if not admin_auth_service.enabled:
        # Fail-Closed：安全配置未就绪时拒绝放行任何管理端请求
        raise HTTPException(status_code=503, detail="管理端未启用")

    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="未登录或会话已过期")

    try:
        payload = admin_auth_service.verify_token(token)
    except AdminAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    # 非安全方法强制校验 X-CSRF-Token 请求头，防御跨站写请求伪造
    if request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        header_token = request.headers.get("x-csrf-token", "")
        try:
            admin_auth_service.verify_csrf(payload, header_token)
        except AdminAuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message)

    return AdminAuthContext(
        username=str(payload.get("sub", "")),
        csrf_token=str(payload.get("csrf", "")),
        ip=request.client.host if request.client else "",
    )


AdminAuthDep = Annotated[AdminAuthContext, Depends(require_admin)]


async def get_admin_dw_service(
    dw_repository: Annotated[DWAdminRepository, Depends(get_admin_dw_repository)],
    audit_repository: Annotated[
        AdminAuditRepository, Depends(get_admin_audit_repository)
    ],
    value_es_repository: Annotated[
        ValueESRepository,
        Depends(_public_value_es_repository),
    ],
    alias_repository: Annotated[
        AdminAliasRepository, Depends(get_admin_alias_repository)
    ],
    ingest_repository: Annotated[
        AdminIngestRepository, Depends(get_admin_ingest_repository)
    ],
) -> AdminDWService:
    """组装一次管理写操作所需的全链路服务（事务写库 + 审计 + ES 同步 + 映射 + 暂存联动）"""
    return AdminDWService(
        dw_repository,
        audit_repository,
        value_es_repository,
        alias_repository,
        ingest_repository,
    )


async def get_admin_ingest_service(
    dw_repository: Annotated[DWAdminRepository, Depends(get_admin_dw_repository)],
    ingest_repository: Annotated[
        AdminIngestRepository, Depends(get_admin_ingest_repository)
    ],
    alias_repository: Annotated[
        AdminAliasRepository, Depends(get_admin_alias_repository)
    ],
    audit_repository: Annotated[
        AdminAuditRepository, Depends(get_admin_audit_repository)
    ],
    value_es_repository: Annotated[
        ValueESRepository,
        Depends(_public_value_es_repository),
    ],
) -> AdminIngestService:
    """组装采集审核流水线（拉取 + 消歧 + 暂存 + 批量入库）"""
    return AdminIngestService(
        dw_repository,
        ingest_repository,
        alias_repository,
        audit_repository,
        value_es_repository,
    )


async def _run_knowledge_rebuild() -> dict:
    """
    进程内安全的全量重建执行体。

    与命令行脚本不同：客户端管理器已由 lifespan 初始化，这里只开
    请求级 Session 组装 MetaKnowledgeService 跑 build，结束时仅关闭
    Session，绝不触碰应用级连接池。
    """
    from app.clients.embedding_client_manager import embedding_client_manager
    from app.clients.es_client_manager import es_client_manager
    from app.clients.qdrant_client_manager import qdrant_client_manager
    from app.repositories.mysql.dw.dw_mysql_repository import DWMySQLRepository
    from app.repositories.mysql.meta.meta_mysql_repository import MetaMySQLRepository
    from app.repositories.qdrant.column_qdrant_repository import (
        ColumnQdrantRepository,
    )
    from app.repositories.qdrant.metric_qdrant_repository import (
        MetricQdrantRepository,
    )
    from app.services.meta_knowledge_service import MetaKnowledgeService

    async with (
        meta_mysql_client_manager.session_factory() as meta_session,
        dw_mysql_client_manager.session_factory() as dw_session,
    ):
        service = MetaKnowledgeService(
            meta_mysql_repository=MetaMySQLRepository(meta_session),
            dw_mysql_repository=DWMySQLRepository(dw_session),
            column_qdrant_repository=ColumnQdrantRepository(
                qdrant_client_manager.client
            ),
            embedding_client=embedding_client_manager.client,
            value_es_repository=ValueESRepository(es_client_manager.client),
            metric_qdrant_repository=MetricQdrantRepository(
                qdrant_client_manager.client
            ),
        )
        await service.build(META_CONFIG_PATH)
    return {"config": str(META_CONFIG_PATH)}


# 知识库运维服务：进程级单例（重建互斥锁与执行状态必须跨请求共享）
admin_knowledge_service = AdminKnowledgeService(rebuild_runner=_run_knowledge_rebuild)


def get_admin_knowledge_service() -> AdminKnowledgeService:
    """知识库运维服务（单例，状态跨请求）"""
    return admin_knowledge_service
