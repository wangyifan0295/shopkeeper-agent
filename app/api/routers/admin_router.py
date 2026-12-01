"""
管理端接口路由

挂载于 /api/admin 前缀下的全部管理接口：
- 认证会话：登录（限流 + 防爆破锁 + 恒定耗时校验）/ 登出（代次失效）/ 自检
- 赛季、棋手、阵营维表的增删改与上下架（外键引用保护）
- 6 人对局的事务级增删改查（6 席位严格完备校验）
- 审计流水分页查询、手动缓存刷新与审计快照一键还原
- 二期：选手曾用名映射、历史战绩合并、外部增量采集审核、知识库运维
除登录外全部经由 require_admin 守卫（HttpOnly Cookie JWT + CSRF 双重校验）。
所有请求体模型开启 extra=forbid，杜绝未知字段混入。
"""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.admin_dependencies import (
    AdminAuthDep,
    get_admin_audit_repository,
    get_admin_dw_service,
    get_admin_ingest_service,
    get_admin_knowledge_service,
    limiter,
    require_admin,
)
from app.conf.admin_security_config import SESSION_EXPIRE_MINUTES
from app.core.context import request_id_ctx_var
from app.core.log import logger
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.services.admin_auth_service import (
    SESSION_COOKIE_NAME,
    AdminAuthError,
    admin_auth_service,
)
from app.services.admin_dw_service import AdminDWService
from app.services.admin_ingest_service import AdminIngestService
from app.services.admin_knowledge_service import AdminKnowledgeService

# 认证路由独立挂载：login 不走 require_admin 守卫，logout / me 需要
admin_auth_router = APIRouter(tags=["admin-auth"])
# 业务路由统一挂 require_admin：GET 校验登录态，写方法再校验 CSRF
admin_router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


async def _write_auth_audit(
    audit_repository: AdminAuditRepository,
    *,
    actor: str,
    action: str,
    summary: str,
    ip: str,
) -> None:
    """登录/登出审计：尽力而为，失败只记日志不影响主流程"""
    try:
        await audit_repository.write_log_now(
            request_id=str(request_id_ctx_var.get()),
            actor=actor[:64],
            action=action,
            target_type="auth",
            target_id="",
            summary=summary,
            ip_address=ip[:64],
        )
    except Exception:
        logger.exception("认证审计日志写入失败")


# ==================== 请求体模型（extra=forbid） ====================


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64, description="管理员用户名")
    password: str = Field(min_length=1, max_length=128, description="管理员口令")


class SeasonBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    season_name: str = Field(min_length=1, max_length=50, description="赛季名称")
    start_time: datetime = Field(description="赛季开始时间（本地时区，含）")
    end_time: datetime | None = Field(
        default=None, description="赛季结束时间（本地时区，不含），空表示进行中"
    )
    sort_order: int = Field(default=1, ge=0, le=99999, description="展示排序权重")

    @field_validator("end_time")
    @classmethod
    def check_time_window(cls, end_time: datetime | None, info) -> datetime | None:
        start_time = info.data.get("start_time")
        if end_time is not None and start_time is not None and end_time <= start_time:
            raise ValueError("赛季结束时间必须晚于开始时间")
        return end_time


class SeasonCreateRequest(SeasonBase):
    season_code: str = Field(
        min_length=1,
        max_length=16,
        pattern=r"^[A-Z0-9_-]+$",
        description="赛季编码，如 S3",
    )


class SeasonUpdateRequest(SeasonBase):
    pass


class NameCreateRequest(BaseModel):
    """棋手 / 阵营新增请求体"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=20, description="名称（唯一主键）")


class EnabledRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool = Field(description="true=上架，false=下架")


class SeatInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seat: int = Field(ge=1, le=6, description="座位号 1-6")
    player_name: str = Field(min_length=1, max_length=50, description="选手昵称")
    lord_name: str = Field(min_length=1, max_length=20, description="所选棋手")
    final_place: int = Field(ge=1, le=6, description="最终名次 1-6")


class MatchBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    season: str = Field(min_length=1, max_length=16, description="所属赛季编码")
    match_date: date = Field(description="对局日期")
    slot_hour: int = Field(ge=0, le=23, description="对局整点小时 0-23")
    banned_faction: str | None = Field(
        default=None, max_length=20, description="禁用阵营，空表示未禁用"
    )
    seats: list[SeatInput] = Field(min_length=6, max_length=6, description="6 个席位")

    @field_validator("seats")
    @classmethod
    def check_seats(cls, seats: list[SeatInput]) -> list[SeatInput]:
        # 6 人席位严格完备：座位号与名次都必须恰好为 1~6，选手同场不重复
        seat_numbers = {item.seat for item in seats}
        places = {item.final_place for item in seats}
        players = [item.player_name.strip() for item in seats]
        if seat_numbers != {1, 2, 3, 4, 5, 6}:
            raise ValueError("6 个席位的座位号必须恰好覆盖 1~6")
        if places != {1, 2, 3, 4, 5, 6}:
            raise ValueError("6 个席位的最终名次必须恰好覆盖 1~6（不允许并列或缺失）")
        if any(not player for player in players):
            raise ValueError("选手昵称不能为空")
        if len(set(players)) != 6:
            raise ValueError("同一场对局的 6 位选手昵称不能重复")
        return seats


class MatchCreateRequest(MatchBase):
    match_id: str = Field(
        min_length=1, max_length=20, description="对局编号，如 2026-12-01T20-万象大赛"
    )


class MatchUpdateRequest(MatchBase):
    pass


# ==================== 认证会话 ====================


@admin_auth_router.post("/api/admin/auth/login")
@limiter.limit("5/minute")
async def admin_login_handler(
    request: Request,
    payload: LoginRequest,
    audit_repository: Annotated[
        AdminAuditRepository, Depends(get_admin_audit_repository)
    ],
):
    """校验口令，下发 HttpOnly 会话 Cookie 并返回 CSRF 令牌"""
    ip = request.client.host if request.client else ""
    try:
        session = admin_auth_service.login(payload.username, payload.password, ip)
    except AdminAuthError as exc:
        await _write_auth_audit(
            audit_repository,
            actor=payload.username,
            action="auth.login_failed",
            summary=f"登录失败：{exc.message}",
            ip=ip,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    await _write_auth_audit(
        audit_repository,
        actor=session.username,
        action="auth.login",
        summary="管理员登录成功",
        ip=ip,
    )
    response = JSONResponse(
        {
            "username": session.username,
            "csrf_token": session.csrf_token,
            "expire_at": session.expire_at,
        }
    )
    # 会话 Cookie：HttpOnly 免疫 XSS 盗取，SameSite=strict + CSRF 令牌双保险
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session.token,
        max_age=SESSION_EXPIRE_MINUTES * 60,
        httponly=True,
        samesite="strict",
        path="/api/admin",
        secure=admin_auth_service.cookie_secure,
    )
    return response


@admin_auth_router.post("/api/admin/auth/logout")
async def admin_logout_handler(
    auth: AdminAuthDep,
    audit_repository: Annotated[
        AdminAuditRepository, Depends(get_admin_audit_repository)
    ],
):
    """自增会话代次使此前签发的全部令牌失效，并清理 Cookie"""
    admin_auth_service.logout()
    await _write_auth_audit(
        audit_repository,
        actor=auth.username,
        action="auth.logout",
        summary="管理员登出",
        ip=auth.ip,
    )
    response = JSONResponse({"message": "已登出"})
    response.delete_cookie(SESSION_COOKIE_NAME, path="/api/admin")
    return response


@admin_auth_router.get("/api/admin/auth/me")
async def admin_me_handler(auth: AdminAuthDep):
    """会话自检：校验登录态并回传 csrf_token（前端内存续存）"""
    return {"username": auth.username, "csrf_token": auth.csrf_token}


# ==================== 赛季维表 ====================


@admin_router.get("/seasons")
async def list_seasons_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """全部赛季列表（含各赛季对局总数与当前默认标识）"""
    return {"seasons": await service.list_seasons()}


@admin_router.post("/seasons")
async def create_season_handler(
    payload: SeasonCreateRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """新增赛季（编码格式与时间窗口已在请求体校验）"""
    return await service.create_season(payload.model_dump(), auth, background_tasks)


@admin_router.put("/seasons/{code}")
async def update_season_handler(
    code: str,
    payload: SeasonUpdateRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """编辑赛季名称、起止时间与排序权重"""
    return await service.update_season(code, payload.model_dump(), auth)


@admin_router.post("/seasons/{code}/set-current")
async def set_current_season_handler(
    code: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """事务内原子地把该赛季设为默认当前赛季（其余全部置 0）"""
    return await service.set_current_season(code, auth)


@admin_router.delete("/seasons/{code}")
async def delete_season_handler(
    code: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """删除空赛季：存在关联对局或为当前赛季时 409 拒绝"""
    return await service.delete_season(code, auth)


# ==================== 棋手维表 ====================


@admin_router.get("/lords")
async def list_lords_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """全部棋手列表（含启用状态与历史登场总次数）"""
    return {"lords": await service.list_lords()}


@admin_router.post("/lords")
async def create_lord_handler(
    payload: NameCreateRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """新增棋手"""
    return await service.create_lord(payload.name.strip(), auth, background_tasks)


@admin_router.patch("/lords/{name}")
async def set_lord_enabled_handler(
    name: str,
    payload: EnabledRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """切换棋手上架 / 下架状态"""
    return await service.set_lord_enabled(name, payload.is_enabled, auth)


@admin_router.delete("/lords/{name}")
async def delete_lord_handler(
    name: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """删除棋手（仅历史登场次数为 0 时允许）"""
    return await service.delete_lord(name, auth)


# ==================== 阵营维表 ====================


@admin_router.get("/factions")
async def list_factions_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """全部阵营列表（含启用状态与历史被禁总场次）"""
    return {"factions": await service.list_factions()}


@admin_router.post("/factions")
async def create_faction_handler(
    payload: NameCreateRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """新增阵营"""
    return await service.create_faction(payload.name.strip(), auth, background_tasks)


@admin_router.patch("/factions/{name}")
async def set_faction_enabled_handler(
    name: str,
    payload: EnabledRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """切换阵营上架 / 下架状态"""
    return await service.set_faction_enabled(name, payload.is_enabled, auth)


@admin_router.delete("/factions/{name}")
async def delete_faction_handler(
    name: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """删除阵营（仅历史被禁场次为 0 时允许）"""
    return await service.delete_faction(name, auth)


# ==================== 对局管理 ====================


@admin_router.get("/matches")
async def list_matches_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
    season: Annotated[str, Query(description="赛季筛选")] = "",
    date_from: Annotated[str, Query(description="日期下限 YYYY-MM-DD")] = "",
    date_to: Annotated[str, Query(description="日期上限 YYYY-MM-DD")] = "",
    faction: Annotated[str, Query(description="禁用阵营筛选")] = "",
    search: Annotated[str, Query(description="选手 / 棋手关键词")] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """多条件分页查询对局与 6 人座位概览"""
    return await service.list_matches(
        page=page,
        page_size=page_size,
        season=season.strip(),
        date_from=date_from.strip(),
        date_to=date_to.strip(),
        faction=faction.strip(),
        search=search.strip(),
    )


@admin_router.get("/matches/{match_id}")
async def get_match_handler(
    match_id: str,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """单场对局头信息与完整 6 人席位明细"""
    return await service.get_match(match_id)


@admin_router.post("/matches")
async def create_match_handler(
    payload: MatchCreateRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """新增一场 6 人对局（主从两张表同一事务写入）"""
    return await service.create_match(payload.model_dump(), auth, background_tasks)


@admin_router.put("/matches/{match_id}")
async def update_match_handler(
    match_id: str,
    payload: MatchUpdateRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """编辑对局与 6 人席位明细（主键不可改，事务内覆盖明细并记快照）"""
    return await service.update_match(
        match_id, payload.model_dump(), auth, background_tasks
    )


@admin_router.delete("/matches/{match_id}")
async def delete_match_handler(
    match_id: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """事务级联删除对局与 6 人明细（完整 before 快照已入审计库）"""
    return await service.delete_match(match_id, auth)


# ==================== 系统与审计 ====================


@admin_router.get("/audit-logs")
async def list_audit_logs_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
    action: Annotated[str, Query(description="动作编码筛选")] = "",
    target_type: Annotated[str, Query(description="对象类型筛选")] = "",
    keyword: Annotated[str, Query(description="摘要 / 目标关键词")] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """分页查询操作审计流水（含前后对比 JSON 快照）"""
    return await service.list_audit_logs(
        page=page,
        page_size=page_size,
        action=action.strip(),
        target_type=target_type.strip(),
        keyword=keyword.strip(),
    )


@admin_router.get("/audit-logs/actions")
async def list_audit_actions_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """去重后的动作编码清单，供审计筛选下拉使用"""
    return {"actions": await service.list_audit_actions()}


@admin_router.post("/system/refresh-cache")
async def refresh_cache_handler(
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """手动清空胜率预测缓存并触发一次 ES 值域增量对齐"""
    return await service.refresh_cache(auth, background_tasks)


# ==================== 选手曾用名映射（二期） ====================


class AliasUpsertRequest(BaseModel):
    """新增 / 更新一条曾用名映射的请求体"""

    model_config = ConfigDict(extra="forbid")

    alias_name: str = Field(
        min_length=1, max_length=50, description="曾用名 / 小号昵称"
    )
    canonical_name: str = Field(
        min_length=1, max_length=50, description="归一后的标准选手名"
    )
    note: str = Field(default="", max_length=255, description="备注说明")


@admin_router.get("/player-aliases")
async def list_player_aliases_handler(
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
    keyword: Annotated[str, Query(description="曾用名 / 标准名关键词")] = "",
):
    """全局曾用名映射字典（采集审核第二层消歧依据）"""
    return {"aliases": await service.list_player_aliases(keyword=keyword.strip())}


@admin_router.post("/player-aliases")
async def upsert_player_alias_handler(
    payload: AliasUpsertRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """新增 / 更新映射并联动刷新待审核队列中的同名座位"""
    return await service.upsert_player_alias(
        payload.alias_name.strip(),
        payload.canonical_name.strip(),
        payload.note.strip(),
        auth,
        background_tasks,
    )


@admin_router.post("/player-aliases/import")
async def import_player_aliases_handler(
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """一次性导入本地存量账本 canonical-renames.json 的映射规则"""
    return await service.import_player_alias_ledger(auth, background_tasks)


@admin_router.delete("/player-aliases/{alias_name}")
async def delete_player_alias_handler(
    alias_name: str,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """删除一条映射规则（只影响后续拉取，不改已入库数据）"""
    return await service.delete_player_alias(alias_name, auth)


# ==================== 历史选手战绩合并（二期） ====================


class MergeRequest(BaseModel):
    """历史昵称合并的请求体（预检与执行共用同一结构）"""

    model_config = ConfigDict(extra="forbid")

    from_name: str = Field(min_length=1, max_length=50, description="待合并的原昵称")
    to_name: str = Field(min_length=1, max_length=50, description="归属的目标标准名")


@admin_router.post("/players/merge-preview")
async def merge_players_preview_handler(
    payload: MergeRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """Dry-Run 预检：受影响场次列表与同场冲突检测，不落任何修改"""
    return await service.merge_players_preview(
        payload.from_name.strip(), payload.to_name.strip()
    )


@admin_router.post("/players/merge")
async def merge_players_handler(
    payload: MergeRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """事务执行历史昵称合并（行级快照可一键还原）"""
    return await service.merge_players_execute(
        payload.from_name.strip(),
        payload.to_name.strip(),
        auth,
        background_tasks,
    )


# ==================== 审计快照一键还原（二期） ====================


@admin_router.post("/audit-logs/{log_id}/restore")
async def restore_audit_log_handler(
    log_id: int,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminDWService, Depends(get_admin_dw_service)],
):
    """按指定审计流水的 before_json 事务级一键还原数据"""
    return await service.restore_audit_log(log_id, auth, background_tasks)


# ==================== 采集审核（二期） ====================


@admin_router.post("/ingest/fetch")
async def ingest_fetch_handler(
    auth: AdminAuthDep,
    service: Annotated[AdminIngestService, Depends(get_admin_ingest_service)],
):
    """从外部数据源增量拉取未入库对局写入待审暂存表（互斥锁保护）"""
    return await service.fetch_new_matches(auth)


@admin_router.get("/ingest/staging")
async def ingest_staging_handler(
    service: Annotated[AdminIngestService, Depends(get_admin_ingest_service)],
    status: Annotated[
        Literal["pending", "ignored"],
        Query(description="pending=待审 / ignored=已忽略"),
    ] = "pending",
    warning_filter: Annotated[
        str, Query(description="warning=含警告 / clean=无警告 / 空=全部")
    ] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """分页查看待审 / 已忽略对局与冲突统计"""
    return await service.list_staging(
        status=status,
        warning_filter=warning_filter,
        page=page,
        page_size=page_size,
    )


class SeatAssignRequest(BaseModel):
    """座位借号指认请求体"""

    model_config = ConfigDict(extra="forbid")

    seat: int = Field(ge=1, le=6, description="座位号 1-6")
    player_name: str = Field(min_length=1, max_length=50, description="真实选手昵称")
    scope: Literal["match", "global"] = Field(
        description="match=仅本场借号指认 / global=写入全局曾用名映射"
    )
    note: str = Field(default="", max_length=255, description="备注（全局映射时生效）")


@admin_router.patch("/ingest/staging/{match_id}/seat")
async def ingest_assign_seat_handler(
    match_id: str,
    payload: SeatAssignRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminIngestService, Depends(get_admin_ingest_service)],
):
    """指认单场某座位选手：仅本场借号，或同步写入全局曾用名映射"""
    return await service.assign_seat(
        match_id,
        payload.seat,
        payload.player_name.strip(),
        payload.scope,
        payload.note.strip(),
        auth,
    )


class IngestCommitRequest(BaseModel):
    """批量入库请求体：ids 为空 = 一键入库全部无冲突场次"""

    model_config = ConfigDict(extra="forbid")

    match_ids: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="勾选的待审对局编号，空列表表示全部无冲突场次",
    )


@admin_router.post("/ingest/commit")
async def ingest_commit_handler(
    payload: IngestCommitRequest,
    background_tasks: BackgroundTasks,
    auth: AdminAuthDep,
    service: Annotated[AdminIngestService, Depends(get_admin_ingest_service)],
):
    """勾选对局单事务批量入库 dw，自动刷新预测缓存与 ES 值域"""
    return await service.commit_matches(
        [mid.strip() for mid in payload.match_ids if mid.strip()],
        auth,
        background_tasks,
    )


class IngestIgnoreRequest(BaseModel):
    """批量忽略 / 恢复待审请求体"""

    model_config = ConfigDict(extra="forbid")

    match_ids: list[str] = Field(
        min_length=1, max_length=100, description="目标对局编号列表"
    )
    ignored: bool = Field(description="true=忽略废局 / false=恢复待审")


@admin_router.post("/ingest/ignore")
async def ingest_ignore_handler(
    payload: IngestIgnoreRequest,
    auth: AdminAuthDep,
    service: Annotated[AdminIngestService, Depends(get_admin_ingest_service)],
):
    """批量忽略废局 / 恢复待审（忽略的场次下次拉取不再弹出）"""
    return await service.ignore_matches(
        [mid.strip() for mid in payload.match_ids if mid.strip()],
        payload.ignored,
        auth,
    )


# ==================== 问数知识库运维（二期） ====================


@admin_router.get("/knowledge/status")
async def knowledge_status_handler(
    service: Annotated[AdminKnowledgeService, Depends(get_admin_knowledge_service)],
):
    """Meta MySQL / Qdrant / ES 三库索引规模与健康状态概览"""
    return await service.get_status()


@admin_router.post("/knowledge/rebuild")
async def knowledge_rebuild_handler(
    auth: AdminAuthDep,
    service: Annotated[AdminKnowledgeService, Depends(get_admin_knowledge_service)],
    audit_repository: Annotated[
        AdminAuditRepository, Depends(get_admin_audit_repository)
    ],
):
    """异步触发元数据知识库全量重建（互斥锁 + 冷却窗口保护）"""
    result = await service.trigger_rebuild(auth)
    try:
        await audit_repository.write_log_now(
            request_id=str(request_id_ctx_var.get()),
            actor=auth.username,
            action="knowledge.rebuild",
            target_type="knowledge",
            target_id="all",
            summary="触发 AI 问数知识库全量重建（Meta / Qdrant / ES）",
            after=result.get("state"),
            ip_address=auth.ip,
        )
    except Exception:
        logger.exception("知识库重建审计日志写入失败")
    return result
