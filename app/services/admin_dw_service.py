"""
管理端数仓业务服务

串联管理写操作的全链路保障，是 /api/admin/* 业务接口的编排层：
1. 事务一致性：对局增删改把「校验 + 快照 + 主从表写入」包进同一事务；
2. 审计快照：每个写操作提交后立即把 before/after 完整快照写入审计库
   （跨库写入无法与业务事务共进退，采用尽力而为 + 显式错误日志）；
3. 缓存即时失效：对局增删改与赛季切换提交后调用 invalidate_cache()，
   下一次预测请求自动毫秒级重训最新全量数据；
4. ES 值域无感增量同步：新选手昵称 / 棋手 / 阵营 / 赛季通过
   BackgroundTasks 幂等写入 ES 值域索引，不 drop_index，问数全程零中断。
"""

from dataclasses import dataclass
from typing import Any

from fastapi import BackgroundTasks, HTTPException

from app.core.context import request_id_ctx_var
from app.core.log import logger
from app.entities.value_info import ValueInfo
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.repositories.mysql.dw.dw_admin_repository import DWAdminRepository
from app.services.winrate_predict_service import winrate_predict_service

# 元数据配置里 sync=true 的字段，其取值需要同步进 ES 值域索引
COLUMN_SEASON_CODE = "dim_season.season_code"
COLUMN_FACTION_NAME = "dim_faction.faction_name"
COLUMN_LORD_NAME = "dim_lord.lord_name"
COLUMN_MATCH_SEASON = "fact_match.season"
COLUMN_MATCH_BANNED = "fact_match.banned_faction"
COLUMN_PLAYER_NAME = "fact_match_player.player_name"
COLUMN_PLAYER_LORD = "fact_match_player.lord_name"

# 全量值域对齐（refresh-cache 用）：7 个 sync 字段对应的库表列
ALL_SYNC_COLUMNS: dict[str, tuple[str, str]] = {
    COLUMN_SEASON_CODE: ("dim_season", "season_code"),
    COLUMN_FACTION_NAME: ("dim_faction", "faction_name"),
    COLUMN_LORD_NAME: ("dim_lord", "lord_name"),
    COLUMN_MATCH_SEASON: ("fact_match", "season"),
    COLUMN_MATCH_BANNED: ("fact_match", "banned_faction"),
    COLUMN_PLAYER_NAME: ("fact_match_player", "player_name"),
    COLUMN_PLAYER_LORD: ("fact_match_player", "lord_name"),
}


@dataclass
class AdminAuthContext:
    """require_admin 守卫产出的请求身份上下文"""

    username: str
    csrf_token: str
    ip: str


class AdminDWService:
    """管理端业务编排：校验 -> 事务写库 -> 审计 -> 缓存失效 -> ES 增量同步"""

    def __init__(
        self,
        dw_repository: DWAdminRepository,
        audit_repository: AdminAuditRepository,
        value_es_repository: ValueESRepository,
    ):
        self.repository = dw_repository
        self.audit_repository = audit_repository
        self.value_es_repository = value_es_repository

    # ==================== 审计与同步公共逻辑 ====================

    async def _write_audit(
        self,
        *,
        action: str,
        target_type: str,
        target_id: str,
        summary: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        auth: AdminAuthContext | None = None,
    ) -> None:
        """尽力而为写审计：业务事务已提交，审计失败不应误导用户重试写操作"""
        try:
            await self.audit_repository.write_log_now(
                request_id=str(request_id_ctx_var.get()),
                actor=auth.username if auth else "system",
                action=action,
                target_type=target_type,
                target_id=target_id,
                summary=summary,
                before=before,
                after=after,
                ip_address=auth.ip if auth else "",
            )
        except Exception:
            logger.exception(f"审计日志写入失败：{action} {target_id}")

    async def sync_es_values_incremental(
        self, values_by_column: dict[str, set[str]]
    ) -> None:
        """把新增字段取值幂等写入 ES 值域索引（BackgroundTasks 中执行）"""
        try:
            await self.value_es_repository.ensure_index()
            value_infos = [
                ValueInfo(id=f"{column_id}.{value}", value=value, column_id=column_id)
                for column_id, values in values_by_column.items()
                for value in values
                if value
            ]
            if value_infos:
                await self.value_es_repository.index(value_infos)
        except Exception:
            # 同步失败不影响管理操作本身，值域可在下次全量构建或刷新缓存时补齐
            logger.exception("ES 值域增量同步失败")

    def _schedule_es_sync(
        self,
        background_tasks: BackgroundTasks,
        values_by_column: dict[str, set[str]],
    ) -> None:
        """值域有新增内容时排一次后台幂等同步"""
        if values_by_column:
            background_tasks.add_task(self.sync_es_values_incremental, values_by_column)

    @staticmethod
    def _es_payload_from_match(match: dict[str, Any]) -> dict[str, set[str]]:
        """从一场对局提取需要同步进 ES 值域的字段取值"""
        payload: dict[str, set[str]] = {
            COLUMN_MATCH_SEASON: {match["season"]},
            COLUMN_PLAYER_NAME: {p["player_name"] for p in match["players"]},
            COLUMN_PLAYER_LORD: {p["lord_name"] for p in match["players"]},
        }
        if match.get("banned_faction"):
            payload[COLUMN_MATCH_BANNED] = {match["banned_faction"]}
        return payload

    # ==================== 赛季维表 ====================

    async def list_seasons(self) -> list[dict]:
        return await self.repository.list_seasons()

    async def create_season(
        self,
        payload: dict[str, Any],
        auth: AdminAuthContext,
        background_tasks: BackgroundTasks,
    ) -> dict:
        code = payload["season_code"]
        async with self.repository.session.begin():
            if await self.repository.season_exists(code):
                raise HTTPException(409, f"赛季编码 {code} 已存在")
            await self.repository.insert_season(payload)
            after = await self.repository.get_season(code)

        await self._write_audit(
            action="season.create",
            target_type="season",
            target_id=code,
            summary=f"新增赛季 {code}（{payload['season_name']}）",
            after=after,
            auth=auth,
        )
        # 新赛季编码要能被 AI 问数立即检索到
        self._schedule_es_sync(
            background_tasks, {COLUMN_SEASON_CODE: {code}, COLUMN_MATCH_SEASON: {code}}
        )
        return after

    async def update_season(
        self, code: str, payload: dict[str, Any], auth: AdminAuthContext
    ) -> dict:
        async with self.repository.session.begin():
            if not await self.repository.season_exists(code):
                raise HTTPException(404, f"赛季 {code} 不存在")
            before = await self.repository.get_season(code)
            await self.repository.update_season(code, payload)
            after = await self.repository.get_season(code)

        await self._write_audit(
            action="season.update",
            target_type="season",
            target_id=code,
            summary=f"编辑赛季 {code}（{payload['season_name']}）",
            before=before,
            after=after,
            auth=auth,
        )
        return after

    async def set_current_season(self, code: str, auth: AdminAuthContext) -> dict:
        async with self.repository.session.begin():
            if not await self.repository.season_exists(code):
                raise HTTPException(404, f"赛季 {code} 不存在")
            seasons = await self.repository.list_seasons()
            previous = next((item for item in seasons if item["is_current"]), None)
            await self.repository.set_current_season(code)
            after = await self.repository.get_season(code)

        await self._write_audit(
            action="season.set_current",
            target_type="season",
            target_id=code,
            summary=(
                f"将默认当前赛季切换为 {code}"
                + (f"（原 {previous['season_code']}）" if previous else "")
            ),
            before=previous,
            after=after,
            auth=auth,
        )
        # 缺省赛季口径变化会影响预测与统计的默认口径，缓存立即失效
        winrate_predict_service.invalidate_cache()
        return after

    async def delete_season(self, code: str, auth: AdminAuthContext) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_season(code)
            if before is None:
                raise HTTPException(404, f"赛季 {code} 不存在")
            if before["is_current"]:
                raise HTTPException(
                    409, f"赛季 {code} 是当前默认赛季，请先将其他赛季设为当前再删除"
                )
            # 事务内 FOR UPDATE 锁定统计引用，防止并发窗口期误删
            match_count = await self.repository.season_match_count_for_update(code)
            if match_count > 0:
                raise HTTPException(
                    409, f"赛季 {code} 下仍有 {match_count} 场对局，不能删除"
                )
            await self.repository.delete_season_row(code)

        await self._write_audit(
            action="season.delete",
            target_type="season",
            target_id=code,
            summary=f"删除空赛季 {code}",
            before=before,
            auth=auth,
        )
        return {"deleted": code}

    # ==================== 棋手维表 ====================

    async def list_lords(self) -> list[dict]:
        return await self.repository.list_lords()

    async def create_lord(
        self, name: str, auth: AdminAuthContext, background_tasks: BackgroundTasks
    ) -> dict:
        async with self.repository.session.begin():
            if await self.repository.lord_exists(name):
                raise HTTPException(409, f"棋手 {name} 已存在")
            await self.repository.insert_lord(name)
            after = await self.repository.get_lord(name)

        await self._write_audit(
            action="lord.create",
            target_type="lord",
            target_id=name,
            summary=f"新增棋手 {name}",
            after=after,
            auth=auth,
        )
        # 新棋手要能被 AI 问数立即检索到（维表目录 + 明细列两个入口）
        self._schedule_es_sync(
            background_tasks, {COLUMN_LORD_NAME: {name}, COLUMN_PLAYER_LORD: {name}}
        )
        return after

    async def set_lord_enabled(
        self, name: str, enabled: bool, auth: AdminAuthContext
    ) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_lord(name)
            if before is None:
                raise HTTPException(404, f"棋手 {name} 不存在")
            await self.repository.set_lord_enabled(name, enabled)
            after = await self.repository.get_lord(name)

        await self._write_audit(
            action="lord.enable" if enabled else "lord.disable",
            target_type="lord",
            target_id=name,
            summary=f"{'上架' if enabled else '下架'}棋手 {name}",
            before=before,
            after=after,
            auth=auth,
        )
        return after

    async def delete_lord(self, name: str, auth: AdminAuthContext) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_lord(name)
            if before is None:
                raise HTTPException(404, f"棋手 {name} 不存在")
            # 事务内 FOR UPDATE 锁定统计登场次数，>0 时引导改用下架
            ref_count = await self.repository.lord_ref_count_for_update(name)
            if ref_count > 0:
                raise HTTPException(
                    409,
                    f"棋手 {name} 已有 {ref_count} 场历史登场，不能删除，可改用下架",
                )
            await self.repository.delete_lord_row(name)

        await self._write_audit(
            action="lord.delete",
            target_type="lord",
            target_id=name,
            summary=f"删除零登场棋手 {name}",
            before=before,
            auth=auth,
        )
        return {"deleted": name}

    # ==================== 阵营维表 ====================

    async def list_factions(self) -> list[dict]:
        return await self.repository.list_factions()

    async def create_faction(
        self, name: str, auth: AdminAuthContext, background_tasks: BackgroundTasks
    ) -> dict:
        async with self.repository.session.begin():
            if await self.repository.faction_exists(name):
                raise HTTPException(409, f"阵营 {name} 已存在")
            await self.repository.insert_faction(name)
            after = await self.repository.get_faction(name)

        await self._write_audit(
            action="faction.create",
            target_type="faction",
            target_id=name,
            summary=f"新增阵营 {name}",
            after=after,
            auth=auth,
        )
        self._schedule_es_sync(background_tasks, {COLUMN_FACTION_NAME: {name}})
        return after

    async def set_faction_enabled(
        self, name: str, enabled: bool, auth: AdminAuthContext
    ) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_faction(name)
            if before is None:
                raise HTTPException(404, f"阵营 {name} 不存在")
            await self.repository.set_faction_enabled(name, enabled)
            after = await self.repository.get_faction(name)

        await self._write_audit(
            action="faction.enable" if enabled else "faction.disable",
            target_type="faction",
            target_id=name,
            summary=f"{'上架' if enabled else '下架'}阵营 {name}",
            before=before,
            after=after,
            auth=auth,
        )
        return after

    async def delete_faction(self, name: str, auth: AdminAuthContext) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_faction(name)
            if before is None:
                raise HTTPException(404, f"阵营 {name} 不存在")
            # 事务内 FOR UPDATE 锁定统计被禁场次，>0 时引导改用下架
            ref_count = await self.repository.faction_ref_count_for_update(name)
            if ref_count > 0:
                raise HTTPException(
                    409,
                    f"阵营 {name} 已有 {ref_count} 场历史被禁，不能删除，可改用下架",
                )
            await self.repository.delete_faction_row(name)

        await self._write_audit(
            action="faction.delete",
            target_type="faction",
            target_id=name,
            summary=f"删除零被禁场次阵营 {name}",
            before=before,
            auth=auth,
        )
        return {"deleted": name}

    # ==================== 对局管理 ====================

    async def list_matches(
        self,
        page: int = 1,
        page_size: int = 20,
        season: str = "",
        date_from: str = "",
        date_to: str = "",
        faction: str = "",
        search: str = "",
    ) -> dict:
        return await self.repository.list_matches(
            page=page,
            page_size=page_size,
            season=season,
            date_from=date_from,
            date_to=date_to,
            faction=faction,
            search=search,
        )

    async def get_match(self, match_id: str) -> dict:
        match = await self.repository.get_match(match_id)
        if match is None:
            raise HTTPException(404, f"对局 {match_id} 不存在")
        return match

    async def _validate_match_payload(
        self, match_id: str, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """事务内校验对局引用完整性，返回可直接入库的 (头信息, 席位) 参数"""

        banned = (payload.get("banned_faction") or "").strip()
        header = {
            "match_id": match_id,
            "season": payload["season"].strip(),
            "match_date": payload["match_date"],
            "slot_hour": int(payload["slot_hour"]),
            "banned_faction": banned or None,
        }
        seats = [
            {
                "seat": int(item["seat"]),
                "player_name": str(item["player_name"]).strip(),
                "lord_name": str(item["lord_name"]).strip(),
                "final_place": int(item["final_place"]),
            }
            for item in payload["seats"]
        ]

        if not await self.repository.season_exists(header["season"]):
            raise HTTPException(
                409, f"赛季 {header['season']} 不存在，请先在维表中创建"
            )
        if header["banned_faction"] and not await self.repository.faction_exists(
            header["banned_faction"]
        ):
            raise HTTPException(
                409, f"禁用阵营 {header['banned_faction']} 不存在，请先在维表中创建"
            )
        missing_lords = [
            seat["lord_name"]
            for seat in seats
            if not await self.repository.lord_exists(seat["lord_name"])
        ]
        if missing_lords:
            raise HTTPException(
                409,
                f"棋手 {'、'.join(sorted(set(missing_lords)))} 不存在，请先在维表中创建",
            )
        return header, seats

    async def create_match(
        self,
        payload: dict[str, Any],
        auth: AdminAuthContext,
        background_tasks: BackgroundTasks,
    ) -> dict:
        match_id = payload["match_id"].strip()
        async with self.repository.session.begin():
            if await self.repository.match_exists(match_id):
                raise HTTPException(409, f"对局编号 {match_id} 已存在")
            header, seats = await self._validate_match_payload(match_id, payload)
            await self.repository.insert_match(header, seats)
            after = await self.repository.get_match(match_id)

        await self._write_audit(
            action="match.create",
            target_type="match",
            target_id=match_id,
            summary=f"新增对局 {match_id}（{payload['season']}）",
            after=after,
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        self._schedule_es_sync(background_tasks, self._es_payload_from_match(after))
        return after

    async def update_match(
        self,
        match_id: str,
        payload: dict[str, Any],
        auth: AdminAuthContext,
        background_tasks: BackgroundTasks,
    ) -> dict:
        async with self.repository.session.begin():
            # 行锁读取原快照，防止并发编辑互相覆盖
            before = await self.repository.get_match_for_update(match_id)
            if before is None:
                raise HTTPException(404, f"对局 {match_id} 不存在")
            header, seats = await self._validate_match_payload(match_id, payload)
            await self.repository.update_match_row(match_id, header)
            # 席位明细采用事务内覆盖式重写，保证 6 行原子一致
            await self.repository.delete_match_seats(match_id)
            await self.repository.insert_match_seats(match_id, seats)
            after = await self.repository.get_match(match_id)

        await self._write_audit(
            action="match.update",
            target_type="match",
            target_id=match_id,
            summary=f"编辑对局 {match_id}（{payload['season']}）",
            before=before,
            after=after,
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        self._schedule_es_sync(background_tasks, self._es_payload_from_match(after))
        return after

    async def delete_match(self, match_id: str, auth: AdminAuthContext) -> dict:
        async with self.repository.session.begin():
            before = await self.repository.get_match_for_update(match_id)
            if before is None:
                raise HTTPException(404, f"对局 {match_id} 不存在")
            # 先删 6 条明细再删头信息，完整 before 快照已留存审计库可还原
            await self.repository.delete_match_seats(match_id)
            await self.repository.delete_match_row(match_id)

        await self._write_audit(
            action="match.delete",
            target_type="match",
            target_id=match_id,
            summary=f"删除对局 {match_id}（{before['season']}）",
            before=before,
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        return {"deleted": match_id}

    # ==================== 系统与审计 ====================

    async def list_audit_logs(
        self,
        page: int = 1,
        page_size: int = 20,
        action: str = "",
        target_type: str = "",
        keyword: str = "",
    ) -> dict:
        return await self.audit_repository.list_logs(
            page=page,
            page_size=page_size,
            action=action,
            target_type=target_type,
            keyword=keyword,
        )

    async def list_audit_actions(self) -> list[str]:
        return await self.audit_repository.list_actions()

    async def refresh_cache(
        self, auth: AdminAuthContext, background_tasks: BackgroundTasks
    ) -> dict:
        """手动清空胜率预测缓存，并对 ES 值域做一次全量对齐（幂等 upsert）"""

        # 逐列收集当前全量取值，交给后台任务幂等补齐 ES 值域索引
        values_by_column: dict[str, set[str]] = {}
        try:
            for column_id, (table, column) in ALL_SYNC_COLUMNS.items():
                values_by_column[column_id] = set(
                    await self.repository.list_distinct_values(table, column)
                )
        except Exception:
            logger.exception("refresh-cache 收集值域失败")
            values_by_column = {}

        winrate_predict_service.invalidate_cache()
        self._schedule_es_sync(background_tasks, values_by_column)

        await self._write_audit(
            action="cache.refresh",
            target_type="cache",
            target_id="",
            summary="手动刷新胜率预测缓存并触发 ES 值域增量对齐",
            auth=auth,
        )
        return {
            "message": "胜率预测缓存已清空，ES 值域增量对齐已在后台执行",
            "synced_values": {
                column: len(values) for column, values in values_by_column.items()
            },
        }
