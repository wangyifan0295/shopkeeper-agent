"""
管理端数仓业务服务

串联管理写操作的全链路保障，是 /api/admin/* 业务接口的编排层：
1. 事务一致性：对局增删改把「校验 + 快照 + 主从表写入」包进同一事务；
2. 审计快照：每个写操作提交后立即把 before/after 完整快照写入审计库
   （跨库写入无法与业务事务共进退，采用尽力而为 + 显式错误日志）；
3. 缓存即时失效：对局增删改与赛季切换提交后调用 invalidate_cache()，
   下一次预测请求自动毫秒级重训最新全量数据；
"""

import json
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from app.core.context import request_id_ctx_var
from app.core.log import logger
from app.repositories.mysql.admin.admin_alias_repository import AdminAliasRepository
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.repositories.mysql.admin.admin_ingest_repository import (
    AdminIngestRepository,
)
from app.repositories.mysql.dw.dw_admin_repository import DWAdminRepository
from app.services.winrate_predict_service import winrate_predict_service


@dataclass
class AdminAuthContext:
    """require_admin 守卫产出的请求身份上下文"""

    username: str
    csrf_token: str
    ip: str


async def validate_match_refs(
    repository: DWAdminRepository,
    season: str,
    banned_faction: str | None,
    seats: list[dict[str, Any]],
    *,
    suffix: str = "不存在，请先在维表中创建",
) -> None:
    """校验一场对局引用的赛季、禁用阵营与全部棋手是否在维表中存在"""
    if not season or not await repository.season_exists(season):
        raise HTTPException(409, f"赛季 {season or '（空）'} {suffix}")
    if banned_faction and not await repository.faction_exists(banned_faction):
        raise HTTPException(409, f"禁用阵营 {banned_faction} {suffix}")
    # 按唯一棋手名校验，减少重复查询
    unique_lords = sorted({str(seat["lord_name"]) for seat in seats})
    missing_lords = [
        lord for lord in unique_lords if not await repository.lord_exists(lord)
    ]
    if missing_lords:
        raise HTTPException(409, f"棋手 {'、'.join(missing_lords)} {suffix}")


class AdminDWService:
    """管理端业务编排：校验 -> 事务写库 -> 审计 -> 缓存失效 -> ES 增量同步"""

    def __init__(
        self,
        dw_repository: DWAdminRepository,
        audit_repository: AdminAuditRepository,
        alias_repository: AdminAliasRepository | None = None,
        ingest_repository: "AdminIngestRepository | None" = None,
    ):
        self.repository = dw_repository
        self.audit_repository = audit_repository
        self.alias_repository = alias_repository
        # 映射规则变更后联动刷新待审核队列需要暂存仓储（无暂存场景可缺省）
        self.ingest_repository = ingest_repository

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

    async def _recheck_pending_staging(self) -> None:
        """维表补录后复核待审队列中的未收录警告，尽力而为不阻断维表保存"""
        if self.ingest_repository is None:
            return
        try:
            async with self.repository.session.begin():
                season_windows = await self.repository.list_season_windows()
                lords = {row["lord_name"] for row in await self.repository.list_lords()}
                factions = {
                    row["faction_name"] for row in await self.repository.list_factions()
                }
            async with self.ingest_repository.session.begin():
                await self.ingest_repository.recheck_pending_warnings(
                    season_windows=season_windows,
                    lords=lords,
                    factions=factions,
                )
        except Exception:
            logger.exception("维表变更后复核待审警告失败")

    # ==================== 赛季维表 ====================

    async def list_seasons(self) -> list[dict]:
        return await self.repository.list_seasons()

    async def create_season(
        self,
        payload: dict[str, Any],
        auth: AdminAuthContext,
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
        # 复核待审队列中的无归属赛季告警
        await self._recheck_pending_staging()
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
        await self._recheck_pending_staging()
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
        self, name: str, auth: AdminAuthContext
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
        # 自动消除待审队列中的未收录棋手告警
        await self._recheck_pending_staging()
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
        self, name: str, auth: AdminAuthContext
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
        await self._recheck_pending_staging()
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

        await validate_match_refs(
            self.repository,
            header["season"],
            header["banned_faction"],
            seats,
        )
        return header, seats

    async def create_match(
        self,
        payload: dict[str, Any],
        auth: AdminAuthContext,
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
        return after

    async def update_match(
        self,
        match_id: str,
        payload: dict[str, Any],
        auth: AdminAuthContext,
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

    # ==================== 选手曾用名映射（二期） ====================

    async def list_player_aliases(self, keyword: str = "") -> list[dict]:
        """全局曾用名映射列表（采集审核第二层消歧的字典来源）"""
        return await self.alias_repository.list_aliases(keyword)

    async def upsert_player_alias(
        self,
        alias_name: str,
        canonical_name: str,
        note: str,
        auth: AdminAuthContext,
    ) -> dict:
        """新增 / 更新一条映射规则，并联动刷新所有待审核场次的席位名"""
        if alias_name == canonical_name:
            raise HTTPException(422, "曾用名与标准名不能相同")
        if not await self.repository.player_name_exists(canonical_name):
            # 标准名必须在库内有过出场，防止把小号映射到一个拼错的空名
            raise HTTPException(
                409, f"标准名「{canonical_name}」在库内没有任何出场记录，请先核对"
            )

        async with self.alias_repository.session.begin():
            await self.alias_repository.upsert_alias(alias_name, canonical_name, note)

        # 联动：待审核队列中所有命中该映射的座位实时刷新
        # （刷新暂存的方法在采集暂存仓储上，映射变更影响的是采集审核队列）
        refreshed = 0
        if self.ingest_repository is not None:
            async with self.ingest_repository.session.begin():
                refreshed = await self.ingest_repository.refresh_pending_with_alias_map(
                    {alias_name: canonical_name}
                )

        await self._write_audit(
            action="alias.upsert",
            target_type="player",
            target_id=alias_name,
            summary=f"设置曾用名映射 {alias_name} → {canonical_name}"
            + (f"（已联动刷新 {refreshed} 场待审核对局）" if refreshed else ""),
            after={"alias": alias_name, "canonical": canonical_name, "note": note},
            auth=auth,
        )
        return {
            "alias_name": alias_name,
            "canonical_name": canonical_name,
            "refreshed_staging": refreshed,
        }

    async def delete_player_alias(
        self, alias_name: str, auth: AdminAuthContext
    ) -> dict:
        """删除一条映射规则（只影响后续拉取，不改已入库数据）"""
        async with self.alias_repository.session.begin():
            await self.alias_repository.delete_alias(alias_name)

        await self._write_audit(
            action="alias.delete",
            target_type="player",
            target_id=alias_name,
            summary=f"删除曾用名映射 {alias_name}",
            before={"alias": alias_name},
            auth=auth,
        )
        return {"deleted": alias_name}

    async def import_player_alias_ledger(
        self, auth: AdminAuthContext
    ) -> dict:
        """一次性导入本地存量账本 canonical-renames.json 的映射规则"""
        try:
            async with self.alias_repository.session.begin():
                result = await self.alias_repository.import_local_ledger()
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))

        # 全量规则重载后统一刷新一遍待审核队列
        # （load 单独包事务：隐式 autobegin 的事务若不关闭，
        #   同一 Session 上后续任何 session.begin 都会报 already begun）
        async with self.alias_repository.session.begin():
            alias_map = await self.alias_repository.load_alias_map()
        refreshed = 0
        if self.ingest_repository is not None:
            async with self.ingest_repository.session.begin():
                refreshed = await self.ingest_repository.refresh_pending_with_alias_map(
                    alias_map
                )

        await self._write_audit(
            action="alias.import",
            target_type="player",
            target_id="",
            summary=(
                f"导入本地存量映射账本：新增/覆盖 {result['imported']} 条，"
                f"跳过 {result['skipped']} 条，联动刷新 {refreshed} 场待审核对局"
            ),
            after=result,
            auth=auth,
        )
        return {**result, "refreshed_staging": refreshed}

    # ==================== 参赛选手名单与改名 / 合并 ====================

    async def list_players(
        self,
        *,
        keyword: str = "",
        sort_by: str = "matches_desc",
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """分页浏览库内参赛选手统计、最近出场与关联曾用名映射"""
        async with self.repository.session.begin():
            players = await self.repository.list_players_summary()

        aliases_by_target: dict[str, list[str]] = {}
        if self.alias_repository is not None:
            async with self.alias_repository.session.begin():
                for row in await self.alias_repository.list_aliases():
                    target = str(row["canonical_name"])
                    aliases_by_target.setdefault(target, []).append(
                        str(row["alias_name"])
                    )

        pending_hits: dict[str, int] = {}
        if self.ingest_repository is not None:
            async with self.ingest_repository.session.begin():
                pending_hits = await self.ingest_repository.count_pending_player_hits()

        enriched = [
            {
                **row,
                "aliases": aliases_by_target.get(row["player_name"], []),
                "pending_hits": pending_hits.get(row["player_name"], 0),
            }
            for row in players
        ]

        total_players = len(enriched)
        low_match_players = sum(1 for row in enriched if row["matches"] <= 2)

        kw = keyword.strip().lower()
        if kw:
            enriched = [
                row
                for row in enriched
                if kw in row["player_name"].lower()
                or any(kw in alias.lower() for alias in row["aliases"])
            ]

        if sort_by == "matches_asc":
            enriched.sort(
                key=lambda row: (
                    row["matches"],
                    row["last_match_date"],
                    row["player_name"],
                )
            )
        elif sort_by == "recent_desc":
            enriched.sort(
                key=lambda row: (row["last_match_date"], row["matches"]),
                reverse=True,
            )
        else:
            enriched.sort(
                key=lambda row: (row["matches"], row["last_match_date"]),
                reverse=True,
            )

        total = len(enriched)
        start = (page - 1) * page_size
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_players": total_players,
            "low_match_players": low_match_players,
            "rows": enriched[start : start + page_size],
        }

    async def rename_player_preview(self, from_name: str, to_name: str) -> dict:
        """选手改名 / 合并预检（Dry-Run）：自动判断直接改新名或合并既有选手"""
        if from_name == to_name:
            raise HTTPException(422, "原昵称与目标名称不能相同")

        async with self.repository.session.begin():
            if not await self.repository.player_name_exists_exact(from_name):
                raise HTTPException(404, f"选手「{from_name}」在库内没有任何出场记录")
            target_exists = await self.repository.player_name_exists_exact(to_name)
            affected, conflicts = await self.repository.merge_preview(
                from_name, to_name
            )
            target_matches = (
                await self.repository.get_player_match_count(to_name)
                if target_exists
                else 0
            )

        alias_count = 0
        if self.alias_repository is not None:
            async with self.alias_repository.session.begin():
                alias_count = len(
                    await self.alias_repository.list_aliases_pointing_to(from_name)
                )

        pending_hits = 0
        if self.ingest_repository is not None:
            async with self.ingest_repository.session.begin():
                pending_map = await self.ingest_repository.count_pending_player_hits()
                pending_hits = pending_map.get(from_name, 0)

        return {
            "from_name": from_name,
            "to_name": to_name,
            "mode": "merge" if target_exists else "rename",
            "target_exists": target_exists,
            "target_matches": target_matches,
            "affected_matches": affected,
            "affected_count": len(affected),
            "conflict_matches": conflicts,
            "has_conflict": bool(conflicts),
            "alias_count": alias_count,
            "pending_hits": pending_hits,
        }

    async def rename_player_execute(
        self,
        from_name: str,
        to_name: str,
        *,
        sync_aliases: bool = True,
        keep_alias: bool = False,
        sync_staging: bool = True,
        auth: AdminAuthContext,
    ) -> dict:
        """事务执行参赛选手改名或合并，并可选联动曾用名映射与待审队列"""
        if from_name == to_name:
            raise HTTPException(422, "原昵称与目标名称不能相同")

        async with self.repository.session.begin():
            if not await self.repository.player_name_exists_exact(from_name):
                raise HTTPException(404, f"选手「{from_name}」在库内没有任何出场记录")
            target_exists = await self.repository.player_name_exists_exact(to_name)
            _, conflicts = await self.repository.merge_preview(from_name, to_name)
            if conflicts:
                raise HTTPException(
                    409,
                    f"存在同场冲突 {len(conflicts)} 场（如 "
                    f"{conflicts[0]['match_id']}），请先在对局管理核实这些场次",
                )
            snapshot = await self.repository.merge_execute_rows(from_name, to_name)
            known_players = await self.repository.list_known_player_names()

        if not snapshot:
            raise HTTPException(404, f"选手「{from_name}」没有可更新的出场记录")

        alias_updated = 0
        alias_self_removed = 0
        aliases_before: list[dict] = []
        keep_alias_before: dict | None = None
        staging_updated = 0

        # alias 与 ingest 共用 admin 库 Session 时，包进同一个事务块防隐式事务冲突
        same_admin_session = (
            self.alias_repository is not None
            and self.ingest_repository is not None
            and self.alias_repository.session is self.ingest_repository.session
        )

        if self.alias_repository is not None:
            async with self.alias_repository.session.begin():
                if sync_aliases:
                    aliases_before = (
                        await self.alias_repository.list_aliases_pointing_to(from_name)
                    )
                if keep_alias:
                    keep_alias_before = await self.alias_repository.get_alias(from_name)
                if sync_aliases:
                    (
                        alias_updated,
                        alias_self_removed,
                    ) = await self.alias_repository.redirect_canonical_name(
                        from_name, to_name
                    )
                if keep_alias:
                    await self.alias_repository.upsert_alias(
                        from_name,
                        to_name,
                        note=f"选手{'合并' if target_exists else '改名'}自动记录",
                    )
                if same_admin_session and sync_staging and self.ingest_repository:
                    staging_updated = (
                        await self.ingest_repository.rename_pending_player(
                            from_name, to_name, known_players
                        )
                    )

        if (
            self.ingest_repository is not None
            and sync_staging
            and not same_admin_session
        ):
            async with self.ingest_repository.session.begin():
                staging_updated = await self.ingest_repository.rename_pending_player(
                    from_name, to_name, known_players
                )

        mode = "merge" if target_exists else "rename"
        action = "player.merge" if target_exists else "player.rename"
        verb = "合并历史选手昵称" if target_exists else "选手改名"
        await self._write_audit(
            action=action,
            target_type="player",
            target_id=to_name,
            summary=(
                f"{verb} {from_name} → {to_name}，改写 {len(snapshot)} 个座位"
                + (f"，联动 {alias_updated} 条映射" if alias_updated else "")
                + (f"，刷新 {staging_updated} 场待审" if staging_updated else "")
            ),
            before={
                "from_name": from_name,
                "to_name": to_name,
                "rows": snapshot,
                "aliases_before": aliases_before,
                "keep_alias_written": keep_alias,
                "keep_alias_before": keep_alias_before,
            },
            after={
                "from_name": from_name,
                "to_name": to_name,
                "mode": mode,
                "count": len(snapshot),
                "alias_updated": alias_updated,
                "alias_self_removed": alias_self_removed,
                "keep_alias": keep_alias,
                "staging_updated": staging_updated,
            },
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        return {
            "from_name": from_name,
            "to_name": to_name,
            "mode": mode,
            "merged_rows": len(snapshot),
            "alias_updated": alias_updated,
            "keep_alias": keep_alias,
            "staging_updated": staging_updated,
        }

    # ==================== 历史选手战绩合并（二期） ====================

    async def merge_players_preview(self, from_name: str, to_name: str) -> dict:
        """合并预检（Dry-Run）：受影响场次与同场冲突检测，不落任何修改"""
        if from_name == to_name:
            raise HTTPException(422, "原昵称与目标标准名不能相同")
        if not await self.repository.player_name_exists(from_name):
            raise HTTPException(404, f"原昵称「{from_name}」在库内没有任何出场记录")
        if not await self.repository.player_name_exists(to_name):
            raise HTTPException(404, f"目标标准名「{to_name}」在库内没有任何出场记录")

        affected, conflicts = await self.repository.merge_preview(from_name, to_name)
        return {
            "from_name": from_name,
            "to_name": to_name,
            "affected_matches": affected,
            "affected_count": len(affected),
            "conflict_matches": conflicts,
            "has_conflict": bool(conflicts),
        }

    async def merge_players_execute(
        self,
        from_name: str,
        to_name: str,
        auth: AdminAuthContext,
    ) -> dict:
        """事务执行历史昵称合并：before 快照精确到每一行 (match_id, seat)"""

        async with self.repository.session.begin():
            # 锁定重做预检：确认此刻仍无同场冲突，防止预检与执行间的并发修改
            _, conflicts = await self.repository.merge_preview(from_name, to_name)
            if conflicts:
                raise HTTPException(
                    409,
                    f"存在同场冲突 {len(conflicts)} 场（如 "
                    f"{conflicts[0]['match_id']}），请先在对局管理核实这些场次",
                )
            snapshot = await self.repository.merge_execute_rows(from_name, to_name)

        if not snapshot:
            raise HTTPException(404, f"原昵称「{from_name}」没有可合并的出场记录")

        await self._write_audit(
            action="player.merge",
            target_type="player",
            target_id=to_name,
            summary=(
                f"合并历史选手昵称 {from_name} → {to_name}，共 {len(snapshot)} 个座位"
            ),
            before={"from_name": from_name, "to_name": to_name, "rows": snapshot},
            after={"from_name": from_name, "to_name": to_name, "count": len(snapshot)},
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        return {
            "from_name": from_name,
            "to_name": to_name,
            "merged_rows": len(snapshot),
        }

    # ==================== 审计快照一键还原（二期） ====================

    # 支持一键还原的动作类型：未列出的动作还原入口直接拒绝
    RESTORABLE_ACTIONS = frozenset(
        {
            "match.delete",
            "match.update",
            "match.restore",
            "player.merge",
            "player.rename",
        }
    )

    async def restore_audit_log(
        self,
        log_id: int,
        auth: AdminAuthContext,
    ) -> dict:
        """按审计流水 before_json 事务级还原数据，还原动作本身也写入新审计"""

        # 读取包进显式事务：出块即提交关闭，避免隐式事务
        # 阻塞同一 Session 上后续 write_log_now 的 begin
        async with self.audit_repository.session.begin():
            log = await self.audit_repository.get_log(log_id)
        if log is None:
            raise HTTPException(404, f"审计流水 #{log_id} 不存在")
        action = str(log["action"])
        if action not in self.RESTORABLE_ACTIONS:
            raise HTTPException(
                409, f"动作 {action} 不支持一键还原（仅对局增删改与选手合并可还原）"
            )
        if not log["before_json"]:
            raise HTTPException(409, f"审计流水 #{log_id} 缺少变更前快照，无法还原")

        try:
            before = json.loads(log["before_json"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise HTTPException(
                409, f"审计流水 #{log_id} 的变更前快照已损坏，无法还原"
            ) from exc

        if action == "match.delete":
            result = await self._restore_deleted_match(before)
            summary = f"还原误删对局 {before.get('match_id')}"
        elif action in ("match.update", "match.restore"):
            result, restored_match = await self._restore_updated_match(before, auth)
            summary = f"将对局 {before.get('match_id')} 回滚至变更前状态"
        else:
            restored, skipped = await self._restore_merged_player(before)
            alias_restored = await self._restore_player_aliases(before)
            result = {"restored_rows": restored, "skipped_changed_rows": skipped}
            if alias_restored > 0:
                result["restored_aliases"] = alias_restored
            restore_label = (
                "还原误改名昵称" if action == "player.rename" else "拆开误合并昵称"
            )
            summary = (
                f"{restore_label} {before.get('from_name')} ← {before.get('to_name')}，"
                f"还原 {restored} 个座位"
                + (f"、{alias_restored} 条映射" if alias_restored else "")
                + (f"（{skipped} 个座位已被后续修改或冲突，跳过）" if skipped else "")
            )

        await self._write_audit(
            # 还原动作统一记 audit.restore；match.update/match.restore 覆盖前状态
            # 另有 match.restore 流水使其可再次还原，这里不重复记录
            action="audit.restore",
            target_type=str(log["target_type"]),
            target_id=str(log["target_id"]),
            summary=f"{summary}（依据审计流水 #{log_id}）",
            before={"source_log_id": log_id},
            after=result if isinstance(result, dict) else None,
            auth=auth,
        )
        winrate_predict_service.invalidate_cache()
        return {"restored": True, "action": f"{action}.restore", "detail": result}

    @staticmethod
    def _extract_snapshot_match(
        match_id: str, before: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """把对局审计快照还原为可校验和入库的 (头信息, 席位) 结构"""
        header = {
            "match_id": match_id,
            "season": str(before.get("season", "")),
            "match_date": before["match_date"],
            "slot_hour": int(before["slot_hour"]),
            "banned_faction": before.get("banned_faction"),
        }
        seats = [
            {
                "seat": int(seat["seat"]),
                "player_name": str(seat["player_name"]),
                "lord_name": str(seat["lord_name"]),
                "final_place": int(seat["final_place"]),
            }
            for seat in before.get("players", [])
        ]
        return header, seats

    async def _restore_deleted_match(self, before: dict[str, Any]) -> dict:
        """按快照插回误删的对局头信息与 6 条席位明细"""
        match_id = str(before.get("match_id", ""))
        if not match_id:
            raise HTTPException(409, "快照缺少对局编号，无法还原")
        header, seats = self._extract_snapshot_match(match_id, before)
        async with self.repository.session.begin():
            if await self.repository.match_exists(match_id):
                raise HTTPException(
                    409,
                    f"对局 {match_id} 当前已存在（可能重新录入过），"
                    "为避免重复数据已阻止还原",
                )
            await validate_match_refs(
                self.repository,
                header["season"],
                header["banned_faction"],
                seats,
                suffix="已不存在，无法还原，请先补建维表",
            )
            await self.repository.insert_match(header, seats)
            restored = await self.repository.get_match(match_id)
        return restored  # type: ignore[return-value]

    async def _restore_updated_match(
        self, before: dict[str, Any], auth: AdminAuthContext
    ) -> tuple[dict, dict]:
        """用快照覆盖恢复误改对局，覆盖前把当前状态记录到还原审计里"""
        match_id = str(before.get("match_id", ""))
        if not match_id:
            raise HTTPException(409, "快照缺少对局编号，无法还原")
        header, seats = self._extract_snapshot_match(match_id, before)
        async with self.repository.session.begin():
            current = await self.repository.get_match_for_update(match_id)
            if current is None:
                raise HTTPException(
                    409, f"对局 {match_id} 当前不存在，请改用「还原误删对局」"
                )
            await validate_match_refs(
                self.repository,
                header["season"],
                header["banned_faction"],
                seats,
                suffix="已不存在，无法还原，请先补建维表",
            )
            await self.repository.update_match_row(match_id, header)
            await self.repository.delete_match_seats(match_id)
            await self.repository.insert_match_seats(match_id, seats)
            restored = await self.repository.get_match(match_id)

        # 覆盖前的状态单独留痕，保证「还原」这一步本身也可再还原
        await self._write_audit(
            action="match.restore",
            target_type="match",
            target_id=match_id,
            summary=f"对局 {match_id} 被审计还原覆盖（覆盖前状态见 before 快照）",
            before=current,
            after=restored,
            auth=auth,
        )
        return {"match_id": match_id, "overwritten_state": current}, restored  # type: ignore[return-value]

    async def _restore_merged_player(self, before: dict[str, Any]) -> tuple[int, int]:
        """按 (match_id, seat, old_name) 精准还原误合并，仅改现名仍为 to_name 的座位"""
        rows = before.get("rows") or []
        if not rows:
            raise HTTPException(409, "合并快照缺少行级明细，无法还原")
        to_name = str(before.get("to_name", ""))
        if not to_name:
            raise HTTPException(409, "合并快照缺少目标标准名，无法还原")
        async with self.repository.session.begin():
            restored, skipped = await self.repository.restore_player_rows(to_name, rows)
        return restored, skipped

    async def _restore_player_aliases(self, before: dict[str, Any]) -> int:
        """同步回滚因选手改名/合并而联动的曾用名映射，保证跨库一致性"""
        if self.alias_repository is None:
            return 0
        from_name = str(before.get("from_name", ""))
        to_name = str(before.get("to_name", ""))
        aliases_before: list[dict] = before.get("aliases_before") or []
        keep_written = bool(before.get("keep_alias_written"))
        keep_before: dict | None = before.get("keep_alias_before")

        if not keep_written and not aliases_before:
            return 0

        restored = 0
        async with self.alias_repository.session.begin():
            if keep_written and from_name:
                current = await self.alias_repository.get_alias(from_name)
                if keep_before is None:
                    if current is not None and current["canonical_name"] == to_name:
                        await self.alias_repository.delete_alias(from_name)
                        restored += 1
                else:
                    if current is not None and current["alias_name"] != keep_before["alias_name"]:
                        await self.alias_repository.delete_alias(current["alias_name"])
                    await self.alias_repository.upsert_alias(
                        str(keep_before["alias_name"]),
                        str(keep_before["canonical_name"]),
                        str(keep_before.get("note", "")),
                    )
                    restored += 1

            for item in aliases_before:
                alias_name = str(item.get("alias_name", ""))
                old_canonical = str(item.get("canonical_name", ""))
                note = str(item.get("note", ""))
                if not alias_name or not old_canonical:
                    continue
                current = await self.alias_repository.get_alias(alias_name)
                if current is None or current["canonical_name"] == to_name:
                    await self.alias_repository.upsert_alias(
                        alias_name, old_canonical, note
                    )
                    restored += 1
        return restored
