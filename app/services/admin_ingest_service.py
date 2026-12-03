"""
管理端外部增量采集编排服务（采集审核链路核心）

把原本「终端跑脚本 + 文本核对 + 全量导库」的三步命令行流程收拢成
管理后台内的可视化流水线：
1. fetch：从 foxminer 增量拉取未入库新场次。座位一律保留站点原始昵称，
   不做任何自动归一（曾用名 / 映射改写均不预执行），只标记警告
   （同名多人 / 无档案 / 库外新选手 / 维表缺失 / 无赛季窗口），
   校验引用完整性后写入 admin.ingest_staging_match 待审暂存表；
2. 指认：单场座位借号指认（仅对当前座位生效）；全局曾用名映射统一在
   「维表配置-选手映射」页维护，映射变更会联动刷新待审队列；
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
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.admin.admin_audit_repository import AdminAuditRepository
from app.repositories.mysql.admin.admin_ingest_repository import (
    NAME_RESOLUTION_WARNINGS,
    AdminIngestRepository,
    resolve_season_for_match,
    sync_duplicate_warnings,
)
from app.repositories.mysql.dw.dw_admin_repository import DWAdminRepository
from app.services.admin_dw_service import (
    COLUMN_PLAYER_LORD,
    COLUMN_PLAYER_NAME,
    AdminAuthContext,
    schedule_es_sync,
    validate_match_refs,
)
from app.services.foxminer_client import FoxminerClient, FoxminerClientError, build_name_index
from app.services.winrate_predict_service import winrate_predict_service

# 外部字段安全上限：与 dw.fact_match / fact_match_player 列宽严格一致
MAX_NAME_LENGTH = 50
MAX_LORD_LENGTH = 20
MAX_FACTION_LENGTH = 20
MAX_MATCH_ID_LENGTH = 20


@dataclass
class IngestStats:
    """一次拉取的统计结果"""

    fetched: int = 0
    skipped_existing: int = 0
    warnings: int = 0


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
        audit_repository: AdminAuditRepository,
        value_es_repository: ValueESRepository,
    ):
        self.repository = dw_repository
        self.ingest_repository = ingest_repository
        self.audit_repository = audit_repository
        self.value_es_repository = value_es_repository
        # 互斥锁挂类属性而非实例：服务依赖按请求级仓储装配（每请求新实例），
        # 若放实例上并发请求会各持一把新锁导致互斥失效
        self._fetch_lock = AdminIngestService.fetch_lock

    # 进程级互斥锁：同一时刻只允许一个外部拉取任务（全实例共享）
    fetch_lock = asyncio.Lock()

    # ==================== 审计与同步 ====================

    async def _write_audit(
        self,
        *,
        action: str,
        target_id: str,
        summary: str,
        auth: AdminAuthContext,
        before: dict | None = None,
        after: dict | None = None,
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
        schedule_es_sync(background_tasks, self.value_es_repository, values_by_column)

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
            # 即便外部没有新场次，也顺带复核一下已有待审场次中已补录维表/赛季的警告
            async with self.repository.session.begin():
                season_windows = await self.repository.list_season_windows()
                lords = {row["lord_name"] for row in await self.repository.list_lords()}
                factions = {
                    row["faction_name"] for row in await self.repository.list_factions()
                }
            async with self.ingest_repository.session.begin():
                rechecked = await self.ingest_repository.recheck_pending_warnings(
                    season_windows=season_windows,
                    lords=lords,
                    factions=factions,
                )
                stats_no_new = await self.ingest_repository.staging_stats()
            return {
                "fetched": 0,
                "skipped_existing": stats.skipped_existing,
                "staged_warnings": 0,
                "pending_total": stats_no_new["pending"],
                "message": (
                    f"没有发现新对局，已自动复核消除 {rechecked} 场维表警告"
                    if rechecked
                    else "没有发现新对局，站点数据与库内一致"
                ),
            }

        # ---- 2) 警告判定依据：identity 目录 + dw 已知名单（不做任何名字改写） ----
        players = await client.fetch_players()
        name_index = build_name_index(players)
        # dw Session 的全部读取也收口为一个显式事务（本请求无 dw 写，纯防隐式悬挂）
        async with self.repository.session.begin():
            known_player_names = await self.repository.list_known_player_names()
            season_windows = await self.repository.list_season_windows()
            lords = {row["lord_name"] for row in await self.repository.list_lords()}
            factions = {
                row["faction_name"] for row in await self.repository.list_factions()
            }

        # ---- 3) 逐场校验 + 写暂存（座位保留原始昵称，仅标警告） ----
        for match_key in new_keys:
            try:
                detail = await client.fetch_match_detail(match_key)
                staging = await self._build_staging_row(
                    match_key,
                    detail,
                    name_index=name_index,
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

        async with self.ingest_repository.session.begin():
            await self.ingest_repository.recheck_pending_warnings(
                season_windows=season_windows,
                lords=lords,
                factions=factions,
            )
        await self._write_audit(
            action="ingest.fetch",
            target_id="",
            summary=(
                f"增量拉取完成：新场次 {stats.fetched} 场已入待审队列"
                f"（含警告 {stats.warnings} 场），站点共 {len(summary_items)} 场"
            ),
            after={"fetched": stats.fetched, "warnings": stats.warnings},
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
        known_player_names: set[str],
        season_windows: list[dict],
        lords: set[str],
        factions: set[str],
    ) -> dict:
        """把一场外部详情转换成暂存行：座位保留原始昵称，只做警告标记。

        不预执行任何名字统一（曾用名归一 / 全局映射改写均由人工在审核台
        指认，或在「选手映射」页维护后联动刷新），只按站点 identity 目录
        与 dw 已知名单标记需要人工留意的警告。
        """

        raw = detail["match"]
        match_id = _check_clean(raw["match_key"], MAX_MATCH_ID_LENGTH, "对局编号")
        match_date = _check_clean(raw["match_date"], 10, "对局日期")
        slot_hour = int(raw["slot_hour"])
        if not 0 <= slot_hour <= 23:
            raise FoxminerClientError(f"对局 {match_id} 整点小时非法：{slot_hour}")
        banned = _clean(raw.get("disabled_faction"), MAX_FACTION_LENGTH) or None

        # 逐座保留原始昵称，warnings 汇总到座位级
        seats: list[dict] = []
        raw_seats: list[dict] = []
        for player in detail["players"]:
            raw_name = _check_clean(player["name"], MAX_NAME_LENGTH, "选手昵称")
            lord = _check_clean(player["character_name"], MAX_LORD_LENGTH, "棋手")
            seat_no = int(player["rank"])
            if not 1 <= seat_no <= 6:
                raise FoxminerClientError(f"对局 {match_id} 座位号非法：{seat_no}")

            warnings: list[str] = []
            # 名字归属核对（只标记，不改写）：
            # 站点 identity 目录里多个选手用过该名 -> 同名多人；查无此人 -> 无档案
            owners = name_index.get(raw_name, [])
            if len(owners) > 1:
                warnings.append("ambiguous_name")
            elif not owners:
                warnings.append("unmapped_name")
            # dw 库内首次出现的新昵称
            if raw_name not in known_player_names:
                warnings.append("new_player")
            if lord not in lords:
                warnings.append("unknown_lord")

            source = (
                "direct"
                if len(owners) == 1 and owners[0]["name"] == raw_name
                else "kept"
            )
            seats.append(
                {
                    "seat": seat_no,
                    "player_name": raw_name,
                    "lord_name": lord,
                    "final_place": seat_no,
                    "source": source,
                    "warnings": warnings,
                }
            )
            raw_seats.append({"seat": seat_no, "raw_name": raw_name, "lord_name": lord})

        if len(seats) != 6 or sorted(s["seat"] for s in seats) != [1, 2, 3, 4, 5, 6]:
            raise FoxminerClientError(f"对局 {match_id} 席位结构异常")

        # 禁用阵营必须已收录，未收录的新阵营按计划高亮提示补录
        if banned and banned not in factions:
            seats[0]["warnings"].append("unknown_faction")

        # 赛季归属：按 dim_season 精确时间区间预填（[start, end) 半开区间）
        season = resolve_season_for_match(season_windows, match_date, slot_hour)
        if season is None:
            season = ""
            seats[0]["warnings"].append("no_season_window")

        # 统一重算同场重名（duplicated_in_match）与整场警告标记
        has_warning = sync_duplicate_warnings(seats)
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
        auth: AdminAuthContext,
    ) -> dict:
        """
        人工指认：把某场某座位指定为真实选手（仅本场借号/代打，只改该座位）。
        全局曾用名映射统一在「维表配置-选手映射」页维护。
        """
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
            previous_name = str(target["player_name"])
            # 首次人工改动前的名字锁定为基准名（origin_name）并记录改动痕迹
            # （assigned_from），供审核台展示「原 X」；后续多次指认不覆盖
            origin_name = str(
                target.get("origin_name")
                or target.get("assigned_from")
                or previous_name
            ).strip()

            target.setdefault("origin_name", origin_name)
            target.setdefault("assigned_from", previous_name)
            target["player_name"] = player_name
            target["source"] = "manual"
            # 人工已核实选手身份，清除全部名字解析类警告（含同名冲突 / 无档案 / 库外新选手）
            target["warnings"] = [
                w
                for w in target.get("warnings", [])
                if w not in NAME_RESOLUTION_WARNINGS
            ]

            has_warning = sync_duplicate_warnings(seats)
            await self.ingest_repository.update_staging_seats(
                match_id, seats, has_warning
            )

        await self._write_audit(
            action="ingest.assign",
            target_id=f"{match_id}#{seat_no}",
            summary=(
                f"指认 {match_id} {seat_no} 号位：{previous_name} → {player_name}"
                "（仅本场借号）"
            ),
            before={
                "match_id": match_id,
                "seat": seat_no,
                "name": previous_name,
                "origin_name": origin_name,
            },
            after={"match_id": match_id, "seat": seat_no, "name": player_name},
            auth=auth,
        )
        return {
            "match_id": match_id,
            "seat": seat_no,
            "player_name": player_name,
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

        if len(match_id) > MAX_MATCH_ID_LENGTH:
            raise HTTPException(
                409,
                f"对局编号 {match_id} 超过 {MAX_MATCH_ID_LENGTH} 字符上限，无法入库",
            )
        if await self.repository.match_exists(match_id):
            raise HTTPException(409, f"对局编号 {match_id} 已存在于库内")
        season = str(staging["season"]).strip()
        banned = staging.get("banned_faction")
        await validate_match_refs(
            self.repository,
            season,
            str(banned) if banned else None,
            seats,
            suffix="未收录或无效，请先在维表补录",
        )
        names = [s["player_name"] for s in seats]
        if len(set(names)) != 6:
            raise HTTPException(409, "同场 6 位选手昵称重复，请先完成借号指认再入库")
        header = {
            "match_id": match_id,
            "season": season,
            "match_date": staging["match_date"],
            "slot_hour": int(staging["slot_hour"]),
            "banned_faction": banned,
        }
        return header, seats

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
            summary=(f"{'忽略' if ignored else '恢复待审'} {count} 场采集对局"),
            auth=auth,
        )
        return {"updated": count}
