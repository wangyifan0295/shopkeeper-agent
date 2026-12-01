"""
管理端外部增量采集编排服务（采集审核链路核心）

把原本「终端跑脚本 + 文本核对 + 全量导库」的三步命令行流程收拢成
管理后台内的可视化流水线：
1. fetch：从 foxminer 增量拉取未入库新场次，执行三层名字消歧
   （identity 归一 -> 全局曾用名映射 -> 待人工指认），校验引用完整性
   后写入 admin.ingest_staging_match 待审暂存表；
2. 指认：单场座位借号指认（仅本场）或写入全局曾用名映射并联动刷新；
3. commit：勾选场次在单事务内写入 dw 并清理暂存、刷新预测缓存与 ES；
4. ignore：废局跳过，下次拉取不再重复弹出。

外部抓取由进程级互斥锁保护：同一时刻只允许一个拉取任务，
运行期间重复点击直接 409，防并发打满外部接口。
"""

import asyncio
from dataclasses import dataclass
from typing import Any

from fastapi import BackgroundTasks, HTTPException

from app.core.context import request_id_ctx_var
from app.core.log import logger
from app.entities.value_info import ValueInfo
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.admin.admin_alias_repository import AdminAliasRepository
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.repositories.mysql.admin.admin_ingest_repository import AdminIngestRepository
from app.repositories.mysql.dw.dw_admin_repository import DWAdminRepository
from app.services.admin_dw_service import (
    COLUMN_PLAYER_LORD,
    COLUMN_PLAYER_NAME,
    AdminAuthContext,
)
from app.services.foxminer_client import (
    FoxminerClient,
    FoxminerClientError,
    build_name_index,
    resolve_conflicts_for_matches,
)
from app.services.winrate_predict_service import winrate_predict_service

# 外部字段安全上限：与 dw 表列宽一致，超长字符串拒绝入暂存
MAX_NAME_LENGTH = 50
MAX_LORD_LENGTH = 20
MAX_FACTION_LENGTH = 20
MAX_MATCH_ID_LENGTH = 32


@dataclass
class IngestStats:
    """一次拉取的统计结果"""

    fetched: int = 0
    skipped_existing: int = 0
    warnings: int = 0
    unqueryable: list[str] | None = None


def _clean(value: Any, max_length: int) -> str:
    """外部字符串统一清洗：去空白 + 截断到安全长度"""
    cleaned = str(value or "").strip()
    return cleaned[:max_length]


def _check_clean(value: Any, max_length: int, label: str) -> str:
    """清洗并校验：非空且不超长，否则按异常数据拒绝该场"""
    cleaned = str(value or "").strip()
    if not cleaned:
        raise FoxminerClientError(f"外部数据 {label} 为空")
    if len(cleaned) > max_length:
        raise FoxminerClientError(f"外部数据 {label} 超长：{cleaned[:40]}…")
    return cleaned


class AdminIngestService:
    """采集审核流水线编排：拉取 -> 消歧 -> 暂存 -> 指认 -> 批量入库"""

    def __init__(
        self,
        dw_repository: DWAdminRepository,
        ingest_repository: AdminIngestRepository,
        alias_repository: AdminAliasRepository,
        audit_repository: AdminAuditRepository,
        value_es_repository: ValueESRepository,
    ):
        self.repository = dw_repository
        self.ingest_repository = ingest_repository
        self.alias_repository = alias_repository
        self.audit_repository = audit_repository
        self.value_es_repository = value_es_repository
        # 互斥锁挂类属性而非实例：服务依赖按请求级仓储装配（每请求新实例），
        # 若放实例上并发请求会各持一把新锁导致互斥失效
        self._fetch_lock = AdminIngestService.fetch_lock

    # 进程级互斥锁：同一时刻只允许一个外部拉取任务（全实例共享）
    fetch_lock = asyncio.Lock()

    # ==================== 审计与同步 ====================

    async def _write_audit(
        self, *, action: str, target_id: str, summary: str, auth: AdminAuthContext,
        before: dict | None = None, after: dict | None = None,
    ) -> None:
        try:
            await self.audit_repository.write_log_now(
                request_id=str(request_id_ctx_var.get()),
                actor=auth.username,
                action=action,
                target_type="ingest",
                target_id=target_id,
                summary=summary[:255],
                before=before,
                after=after,
                ip_address=auth.ip,
            )
        except Exception:
            logger.exception(f"采集审计日志写入失败：{action}")

    def _schedule_es_sync(
        self, background_tasks: BackgroundTasks, values_by_column: dict[str, set[str]]
    ) -> None:
        if not values_by_column:
            return

        async def _sync() -> None:
            try:
                await self.value_es_repository.ensure_index()
                infos = [
                    ValueInfo(id=f"{col}.{val}", value=val, column_id=col)
                    for col, values in values_by_column.items()
                    for val in values
                    if val
                ]
                if infos:
                    await self.value_es_repository.index(infos)
            except Exception:
                logger.exception("采集入库 ES 值域增量同步失败")

        background_tasks.add_task(_sync)

    # ==================== 一键检查更新（拉取） ====================

    async def fetch_new_matches(self, auth: AdminAuthContext) -> dict:
        """从外部数据源增量拉取未入库对局，消歧校验后写入待审暂存表"""

        if self._fetch_lock.locked():
            raise HTTPException(409, "已有采集任务正在执行中，请稍候再试")

        async with self._fetch_lock:
            client = FoxminerClient()
            try:
                return await self._do_fetch(client, auth)
            except FoxminerClientError as exc:
                raise HTTPException(502, f"外部数据源异常：{exc}")
            finally:
                await client.close()

    async def _do_fetch(self, client: FoxminerClient, auth: AdminAuthContext) -> dict:
        # ---- 1) 差集计算：站点摘要列表 - dw 已入库 - 暂存已有（含忽略） ----
        summary_items = await client.fetch_match_keys()
        # dw 读取同样显式收口，防止隐式事务悬挂阻塞后续写入
        async with self.repository.session.begin():
            existing_ids = await self.repository.list_all_match_ids()
        # 读取包显式事务：出块即提交关闭，防止隐式事务阻塞
        # 同一 Session 上后续 upsert_staging 的 begin()
        async with self.ingest_repository.session.begin():
            staged_ids = await self.ingest_repository.list_staged_ids()
        new_keys = [
            item["match_key"]
            for item in summary_items
            if item["match_key"] not in existing_ids
            and item["match_key"] not in staged_ids
        ]
        stats = IngestStats(skipped_existing=len(summary_items) - len(new_keys))

        # 统计读取同样显式收口，防止隐式事务把后续审计写入一并回滚
        async with self.ingest_repository.session.begin():
            stats_no_new = await self.ingest_repository.staging_stats()

        if not new_keys:
            return {
                "fetched": 0,
                "skipped_existing": stats.skipped_existing,
                "staged_warnings": 0,
                "pending_total": stats_no_new["pending"],
                "message": "没有发现新对局，站点数据与库内一致",
            }

        # ---- 2) 消歧依据：identity 目录 + 全局曾用名映射 ----
        players = await client.fetch_players()
        name_index = build_name_index(players)
        # 同理：admin Session 上先读后写的组合必须显式收口隐式事务
        async with self.alias_repository.session.begin():
            alias_map = await self.alias_repository.load_alias_map()
        # dw Session 的全部读取也收口为一个显式事务（本请求无 dw 写，纯防隐式悬挂）
        async with self.repository.session.begin():
            known_player_names = await self.repository.list_known_player_names()
            season_windows = await self.repository.list_season_windows()
            lords = {
                row["lord_name"]
                for row in await self.repository.list_lords()
            }
            factions = {
                row["faction_name"]
                for row in await self.repository.list_factions()
            }

        # ---- 3) 差集场次里出现的名字集合，用于精准的同名档案对账 ----
        detail_cache: dict[str, dict] = {}
        for match_key in new_keys:
            detail_cache[match_key] = await client.fetch_match_detail(match_key)
        pending_names = {
            _clean(p["name"], MAX_NAME_LENGTH)
            for detail in detail_cache.values()
            for p in detail["players"]
        }
        overrides, unqueryable = await resolve_conflicts_for_matches(
            client, name_index, new_keys, pending_names
        )
        stats.unqueryable = unqueryable

        # ---- 4) 逐场消歧 + 校验 + 写暂存 ----
        for match_key in new_keys:
            try:
                staging = await self._build_staging_row(
                    match_key,
                    detail_cache[match_key],
                    name_index=name_index,
                    alias_map=alias_map,
                    overrides=overrides,
                    known_player_names=known_player_names,
                    season_windows=season_windows,
                    lords=lords,
                    factions=factions,
                )
            except (FoxminerClientError, ValueError, KeyError, TypeError) as exc:
                # 单场异常数据（含字段类型/缺失）：记日志跳过，不中断整批拉取
                logger.warning(f"对局 {match_key} 数据异常，已跳过：{exc}")
                continue
            async with self.ingest_repository.session.begin():
                await self.ingest_repository.upsert_staging(staging)
            stats.fetched += 1
            if staging["has_warning"]:
                stats.warnings += 1

        await self._write_audit(
            action="ingest.fetch",
            target_id="",
            summary=(
                f"增量拉取完成：新场次 {stats.fetched} 场已入待审队列"
                f"（含警告 {stats.warnings} 场），站点共 {len(summary_items)} 场"
            ),
            after={
                "fetched": stats.fetched,
                "warnings": stats.warnings,
                "unqueryable": unqueryable,
            },
            auth=auth,
        )
        async with self.ingest_repository.session.begin():
            final_stats = await self.ingest_repository.staging_stats()
        return {
            "fetched": stats.fetched,
            "skipped_existing": stats.skipped_existing,
            "staged_warnings": stats.warnings,
            "pending_total": final_stats["pending"],
            "message": (
                f"已拉取 {stats.fetched} 场新对局进入待审队列"
                + (f"，其中 {stats.warnings} 场含需核对警告" if stats.warnings else "")
            ),
        }

    async def _build_staging_row(
        self,
        match_key: str,
        detail: dict,
        *,
        name_index: dict[str, list[dict]],
        alias_map: dict[str, str],
        overrides: dict[tuple[str, str], str],
        known_player_names: set[str],
        season_windows: list[dict],
        lords: set[str],
        factions: set[str],
    ) -> dict:
        """把一场外部详情转换成暂存行：三层消歧 + 警告标记"""

        raw = detail["match"]
        match_id = _check_clean(raw["match_key"], MAX_MATCH_ID_LENGTH, "对局编号")
        match_date = _check_clean(raw["match_date"], 10, "对局日期")
        slot_hour = int(raw["slot_hour"])
        if not 0 <= slot_hour <= 23:
            raise FoxminerClientError(f"对局 {match_id} 整点小时非法：{slot_hour}")
        banned = _clean(raw.get("disabled_faction"), MAX_FACTION_LENGTH) or None

        # 三层消歧逐座执行，warnings 汇总到座位级
        seats: list[dict] = []
        raw_seats: list[dict] = []
        for player in detail["players"]:
            raw_name = _check_clean(player["name"], MAX_NAME_LENGTH, "选手昵称")
            lord = _check_clean(player["character_name"], MAX_LORD_LENGTH, "棋手")
            seat_no = int(player["rank"])
            if not 1 <= seat_no <= 6:
                raise FoxminerClientError(f"对局 {match_id} 座位号非法：{seat_no}")

            warnings: list[str] = []
            source = "kept"
            final_name = raw_name

            # 第一层：identity 唯一归属自动归一到当前昵称
            owners = name_index.get(raw_name, [])
            if len(owners) == 1:
                final_name = _clean(owners[0]["name"], MAX_NAME_LENGTH)
                source = "identity" if final_name != raw_name else "direct"
            elif len(owners) > 1:
                # 同名冲突：优先档案对账结果，没对上的按名保留并标警告
                override = overrides.get((match_id, raw_name))
                if override:
                    final_name = _clean(override, MAX_NAME_LENGTH)
                    source = "identity"
                else:
                    warnings.append("ambiguous_name")
            else:
                warnings.append("unmapped_name")

            # 第二层：全局曾用名映射（identity 层之后仍命中的小号）
            if final_name in alias_map and alias_map[final_name] != final_name:
                final_name = alias_map[final_name]
                source = "alias"

            # 警告：库外首次出现的新昵称 / 未收录棋手
            if final_name not in known_player_names:
                warnings.append("new_player")
            if lord not in lords:
                warnings.append("unknown_lord")

            seats.append(
                {
                    "seat": seat_no,
                    "player_name": final_name,
                    "lord_name": lord,
                    "final_place": seat_no,
                    "source": source,
                    "warnings": warnings,
                }
            )
            raw_seats.append(
                {"seat": seat_no, "raw_name": raw_name, "lord_name": lord}
            )

        if len(seats) != 6 or sorted(s["seat"] for s in seats) != [1, 2, 3, 4, 5, 6]:
            raise FoxminerClientError(f"对局 {match_id} 席位结构异常")
        # 同场 6 人重名检查（借号同局可能撞名，标记提醒人工核对）
        names = [s["player_name"] for s in seats]
        for seat in seats:
            if names.count(seat["player_name"]) > 1:
                if "duplicated_in_match" not in seat["warnings"]:
                    seat["warnings"].append("duplicated_in_match")

        # 禁用阵营必须已收录，未收录的新阵营按计划高亮提示补录
        if banned and banned not in factions:
            seats[0]["warnings"].append("unknown_faction")

        # 赛季归属：按 dim_season 时间区间预填（[start, end) 半开区间）
        season = self._resolve_season(season_windows, match_date)
        if season is None:
            season = ""
            seats[0]["warnings"].append("no_season_window")

        has_warning = int(any(seat["warnings"] for seat in seats))
        return {
            "match_id": match_id,
            "season": season,
            "match_date": match_date,
            "slot_hour": slot_hour,
            "banned_faction": banned,
            "raw_seats": raw_seats,
            "seats": seats,
            "has_warning": has_warning,
        }

    @staticmethod
    def _resolve_season(
        season_windows: list[dict], match_date: str
    ) -> str | None:
        """按日期找到归属赛季：[start_time, end_time) 区间内，无 end 表示未封顶"""
        for window in season_windows:
            start = str(window["start_time"])
            end = window.get("end_time")
            if match_date >= start and (not end or match_date < str(end)):
                return str(window["season_code"])
        return None

    # ==================== 暂存查询 / 座位指认 ====================

    async def list_staging(
        self,
        status: str = "pending",
        warning_filter: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """待审 / 已忽略对局分页列表 + 顶部统计"""
        result = await self.ingest_repository.list_staging(
            status=status,
            warning_filter=warning_filter,
            page=page,
            page_size=page_size,
        )
        result["stats"] = await self.ingest_repository.staging_stats()
        return result

    async def assign_seat(
        self,
        match_id: str,
        seat_no: int,
        player_name: str,
        scope: str,
        note: str,
        auth: AdminAuthContext,
    ) -> dict:
        """
        第三层人工指认：把某场某座位指定为真实选手。

        - scope=match：仅本场借号指认，只改该暂存座位（source=manual）；
        - scope=global：写入全局曾用名映射，并联动刷新待审队列中同名座位。
        """
        # 全局指认先校验标准名（与「选手映射」页同一口径），失败时座位不动
        if scope == "global" and not await self.repository.player_name_exists(
            player_name
        ):
            raise HTTPException(
                409,
                f"标准名「{player_name}」在库内没有任何出场记录，"
                "如确为新选手请先录入一场对局或改用「仅本场」指认",
            )
        async with self.ingest_repository.session.begin():
            staging = await self.ingest_repository.get_staging(match_id)
            if staging is None:
                raise HTTPException(404, f"待审对局 {match_id} 不存在")
            if staging["status"] != "pending":
                raise HTTPException(409, f"对局 {match_id} 已被忽略，请先恢复待审")

            seats = staging["seats"]
            target = next((s for s in seats if s["seat"] == seat_no), None)
            if target is None:
                raise HTTPException(404, f"座位 {seat_no} 不存在")
            previous_name = target["player_name"]
            target["player_name"] = player_name
            target["source"] = "manual"
            # 人工指认消除了库外警告，但保留曾用名痕迹便于追溯
            target["warnings"] = [w for w in target["warnings"] if w != "new_player"]
            target["assigned_from"] = previous_name

            # 指认后重算同场重名警告
            names = [s["player_name"] for s in seats]
            for seat in seats:
                duplicated = names.count(seat["player_name"]) > 1
                if duplicated and "duplicated_in_match" not in seat["warnings"]:
                    seat["warnings"].append("duplicated_in_match")
                if not duplicated:
                    seat["warnings"] = [
                        w for w in seat["warnings"] if w != "duplicated_in_match"
                    ]
            has_warning = int(any(seat["warnings"] for seat in seats))
            await self.ingest_repository.update_staging_seats(
                match_id, seats, has_warning
            )

        refreshed = 0
        if scope == "global":
            async with self.alias_repository.session.begin():
                await self.alias_repository.upsert_alias(
                    previous_name, player_name, note or "采集审核全局指认"
                )
            async with self.ingest_repository.session.begin():
                refreshed = await self.ingest_repository.refresh_pending_with_alias_map(
                    {previous_name: player_name}
                )

        await self._write_audit(
            action="ingest.assign",
            target_id=f"{match_id}#{seat_no}",
            summary=(
                f"指认 {match_id} {seat_no} 号位：{previous_name} → {player_name}"
                + ("（写入全局曾用名映射）" if scope == "global" else "（仅本场借号）")
            ),
            before={"match_id": match_id, "seat": seat_no, "name": previous_name},
            after={"match_id": match_id, "seat": seat_no, "name": player_name},
            auth=auth,
        )
        return {
            "match_id": match_id,
            "seat": seat_no,
            "player_name": player_name,
            "scope": scope,
            "refreshed_staging": refreshed,
        }

    # ==================== 批量入库 / 忽略 ====================

    async def commit_matches(
        self,
        match_ids: list[str],
        auth: AdminAuthContext,
        background_tasks: BackgroundTasks,
    ) -> dict:
        """
        勾选场次单事务批量入库。

        match_ids 为空时按「一键入库全部无冲突场次」语义，自动选取
        全部 pending 且 has_warning=0 的场次。含警告场次必须逐场核对
        后显式勾选，防止带着同名冲突或未收录维表的数据污染数仓。
        """
        async with self.ingest_repository.session.begin():
            staging_rows: list[dict] = []
            if match_ids:
                for match_id in match_ids:
                    staging = await self.ingest_repository.get_staging(match_id)
                    if staging is None:
                        raise HTTPException(404, f"待审对局 {match_id} 不存在")
                    if staging["status"] != "pending":
                        raise HTTPException(409, f"对局 {match_id} 已被忽略")
                    staging_rows.append(staging)
            else:
                clean = await self.ingest_repository.list_staging(
                    status="pending", warning_filter="clean", page=1, page_size=500
                )
                staging_rows = clean["rows"]
                if not staging_rows:
                    raise HTTPException(
                        409, "当前没有可直接入库的无冲突场次，请先核对警告项"
                    )
                match_ids = [row["match_id"] for row in staging_rows]

        # ---- dw 单事务批量写入：任一场次校验失败即整体回滚（方案约定口径） ----
        committed: list[dict] = []
        async with self.repository.session.begin():
            for staging in staging_rows:
                try:
                    header, seats = await self._prepare_match_for_dw(staging)
                except HTTPException as exc:
                    # 失败场次留在待审队列，整批回滚后报告明细
                    logger.warning(
                        f"对局 {staging['match_id']} 入库校验失败：{exc.detail}"
                    )
                    committed.append(
                        {"match_id": staging["match_id"], "error": str(exc.detail)}
                    )
                    raise HTTPException(
                        409,
                        f"对局 {staging['match_id']} 校验失败，本批已整体回滚：{exc.detail}",
                    ) from exc
                await self.repository.insert_match(header, seats)
                committed.append(
                    {"match_id": staging["match_id"], "season": header["season"]}
                )

        # dw 提交成功后再清理暂存行（admin 库与 dw 无法共事务，失败可重拉重入库）
        async with self.ingest_repository.session.begin():
            await self.ingest_repository.delete_staged(match_ids)

        for staging in staging_rows:
            await self._write_audit(
                action="ingest.commit_match",
                target_id=staging["match_id"],
                summary=f"采集入库对局 {staging['match_id']}（{staging['season']}）",
                after={"season": staging["season"]},
                auth=auth,
            )

        self._schedule_es_sync(
            background_tasks,
            {
                COLUMN_PLAYER_NAME: {
                    seat["player_name"]
                    for staging in staging_rows
                    for seat in staging["seats"]
                },
                COLUMN_PLAYER_LORD: {
                    seat["lord_name"]
                    for staging in staging_rows
                    for seat in staging["seats"]
                },
            },
        )
        winrate_predict_service.invalidate_cache()
        await self._write_audit(
            action="ingest.commit",
            target_id="",
            summary=f"批量入库 {len(staging_rows)} 场采集对局（单事务）",
            after={"committed": committed},
            auth=auth,
        )
        return {
            "committed": len(staging_rows),
            "failed": 0,
            "detail": committed,
        }

    async def _prepare_match_for_dw(self, staging: dict) -> tuple[dict, list[dict]]:
        """单场入库数据组装与完整校验（不写库，供批量事务内逐场调用）"""
        match_id = staging["match_id"]
        try:
            seats = [
                {
                    "seat": int(s["seat"]),
                    "player_name": str(s["player_name"]),
                    "lord_name": str(s["lord_name"]),
                    "final_place": int(s["final_place"]),
                }
                for s in staging["seats"]
            ]
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(
                409, f"暂存席位数据异常：{exc}，请重新拉取该场次"
            ) from exc

        if await self.repository.match_exists(match_id):
            raise HTTPException(409, f"对局编号 {match_id} 已存在于库内")
        header, seats = await self._validate_for_dw(
            {
                "match_id": match_id,
                "season": staging["season"],
                "match_date": staging["match_date"],
                "slot_hour": staging["slot_hour"],
                "banned_faction": staging["banned_faction"],
                "seats": seats,
            }
        )
        names = [s["player_name"] for s in seats]
        if len(set(names)) != 6:
            raise HTTPException(409, "同场 6 位选手昵称重复，请先完成借号指认再入库")
        return header, seats

    async def _validate_for_dw(
        self, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict]]:
        """入库前引用完整性校验，口径与手工新增对局保持一致"""
        season = str(payload["season"]).strip()
        if not season or not await self.repository.season_exists(season):
            raise HTTPException(409, f"赛季 {season or '（空）'} 无效，请先补维表")
        banned = payload.get("banned_faction")
        if banned and not await self.repository.faction_exists(str(banned)):
            raise HTTPException(409, f"禁用阵营 {banned} 未收录，请先在维表补录")
        missing = [
            s["lord_name"]
            for s in payload["seats"]
            if not await self.repository.lord_exists(s["lord_name"])
        ]
        if missing:
            raise HTTPException(
                409, f"棋手 {'、'.join(sorted(set(missing)))} 未收录，请先在维表补录"
            )
        return (
            {
                "match_id": payload["match_id"],
                "season": season,
                "match_date": payload["match_date"],
                "slot_hour": int(payload["slot_hour"]),
                "banned_faction": banned,
            },
            payload["seats"],
        )

    async def ignore_matches(
        self, match_ids: list[str], ignored: bool, auth: AdminAuthContext
    ) -> dict:
        """批量忽略废局 / 恢复待审"""
        if not match_ids:
            raise HTTPException(422, "请先选择要操作的对局")
        async with self.ingest_repository.session.begin():
            count = await self.ingest_repository.set_status(
                match_ids, "ignored" if ignored else "pending"
            )
        await self._write_audit(
            action="ingest.ignore" if ignored else "ingest.restore",
            target_id=",".join(match_ids)[:64],
            summary=(
                f"{'忽略' if ignored else '恢复待审'} {count} 场采集对局"
            ),
            auth=auth,
        )
        return {"updated": count}
