"""
管理端操作审计仓储

负责把全链路管理操作（登录、维表变更、对局增删改、缓存刷新）写入独立
admin 库的 admin_audit_log 表，并提供分页筛选查询能力供审计日志页面使用。
before_json / after_json 完整保留变更前后的数据快照：即使误删一场对局，
原 fact_match 头信息与 6 条 fact_match_player 明细也随时可从审计流水还原。
"""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class AdminAuditRepository:
    """审计日志写入与分页查询"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def write_log(
        self,
        *,
        request_id: str,
        actor: str,
        action: str,
        target_type: str,
        target_id: str = "",
        summary: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        ip_address: str = "",
    ) -> None:
        """写入一条审计流水；快照字典序列化为 JSON 字符串存入 JSON 列"""

        await self.session.execute(
            text(
                "INSERT INTO admin_audit_log "
                "(request_id, actor, action, target_type, target_id, summary, "
                " before_json, after_json, ip_address) "
                "VALUES (:request_id, :actor, :action, :target_type, :target_id, "
                ":summary, :before_json, :after_json, :ip_address)"
            ),
            {
                "request_id": str(request_id)[:64],
                "actor": str(actor)[:64],
                "action": action[:64],
                "target_type": target_type[:32],
                "target_id": str(target_id)[:64],
                "summary": summary[:255],
                "before_json": json.dumps(before, ensure_ascii=False) if before else None,
                "after_json": json.dumps(after, ensure_ascii=False) if after else None,
                "ip_address": ip_address[:64],
            },
        )

    async def write_log_now(self, **kwargs: Any) -> None:
        """单条审计独立成事务立即落库（登录/登出等无业务事务可挂靠的场景）

        若同一请求内先做过未显式收口的读取，Session 上会残留一个只含
        SELECT 的隐式事务；复用它写入会因无人提交而随请求结束被回滚，
        审计静默丢失。因此这里显式回滚掉只读事务后开新事务写入。
        """
        if self.session.in_transaction():
            await self.session.rollback()
        async with self.session.begin():
            await self.write_log(**kwargs)

    async def get_log(self, log_id: int) -> dict | None:
        """按主键取单条审计流水（一键还原入口用）"""
        row = (
            (
                await self.session.execute(
                    text(
                        "select id, request_id, actor, action, target_type, target_id, "
                        "summary, before_json, after_json, ip_address, created_at "
                        "from admin_audit_log where id = :id"
                    ),
                    {"id": log_id},
                )
            )
            .mappings()
            .fetchone()
        )
        return dict(row) if row else None

    async def list_logs(
        self,
        page: int = 1,
        page_size: int = 20,
        action: str = "",
        target_type: str = "",
        keyword: str = "",
    ) -> dict:
        """分页查询审计流水：按动作、对象类型与摘要/目标关键词筛选"""

        conditions = []
        params: dict[str, Any] = {}

        if action:
            conditions.append("action = :action")
            params["action"] = action
        if target_type:
            conditions.append("target_type = :target_type")
            params["target_type"] = target_type
        if keyword:
            conditions.append("(summary LIKE :keyword OR target_id LIKE :keyword)")
            params["keyword"] = f"%{keyword}%"

        where_clause = ("where " + " and ".join(conditions)) if conditions else ""

        total = (
            await self.session.execute(
                text(f"select count(*) from admin_audit_log {where_clause}"), params
            )
        ).scalar()

        rows = (
            (
                await self.session.execute(
                    text(
                        f"select id, request_id, actor, action, target_type, target_id, "
                        f"summary, before_json, after_json, ip_address, created_at "
                        f"from admin_audit_log {where_clause} "
                        f"order by id desc limit :limit offset :offset"
                    ),
                    {**params, "limit": page_size, "offset": (page - 1) * page_size},
                )
            )
            .mappings()
            .fetchall()
        )

        return {
            "total": int(total or 0),
            "page": page,
            "page_size": page_size,
            "rows": [dict(row) for row in rows],
        }

    async def list_actions(self) -> list[str]:
        """去重返回全部动作编码，供前端审计筛选下拉使用"""
        rows = (
            await self.session.execute(
                text("select distinct action from admin_audit_log order by action")
            )
        ).fetchall()
        return [row[0] for row in rows]
