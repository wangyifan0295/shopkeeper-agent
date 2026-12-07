"""
管理端二期核心链路离线单元测试（零外部依赖，内存假仓储）

覆盖本次评审修复的高风险边界：
1. 赛季精确时间窗口判定（按 start_time 倒序 + 日期整点，防未封口老赛季吞掉新赛季）；
2. 采集保留原始昵称仅标警告、仅本场指认清除名字警告并重算同场重名；
3. 维表补录后待审警告自动消除（recheck_pending_warnings）；
4. 审计一键还原（player.merge 精准传 to_name 防 0 行失效、match.restore 闭环与棋手校验）；
5. 知识库重建并发互斥锁防重入。

用法：
    uv run python -m unittest app/scripts/test_admin_phase2.py
"""

import json
import unittest
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException

from app.repositories.mysql.admin.admin_ingest_repository import (
    NAME_RESOLUTION_WARNINGS,
    resolve_season_for_match,
    sync_duplicate_warnings,
)
from app.services.admin_dw_service import AdminAuthContext, AdminDWService
from app.services.admin_ingest_service import MAX_MATCH_ID_LENGTH, AdminIngestService
from app.services.foxminer_client import FoxminerClientError


class _FakeSession:
    @asynccontextmanager
    async def begin(self):
        yield


class _FakeDWRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.seasons = {"S1", "S2"}
        self.factions = {"大河流域", "逐鹿"}
        self.lords = {"阿离", "镜", "白歌", "马可", "香香", "玉环"}
        self.matches: dict[str, dict[str, Any]] = {}
        self.restored_calls: list[tuple[str, list[dict]]] = []
        self.player_names = {"甲", "乙", "丙", "丁", "戊", "己"}

    async def season_exists(self, code: str) -> bool:
        return code in self.seasons

    async def faction_exists(self, name: str) -> bool:
        return name in self.factions

    async def lord_exists(self, name: str) -> bool:
        return name in self.lords

    async def player_name_exists(self, name: str) -> bool:
        if self.matches:
            return any(
                seat["player_name"] == name
                for match in self.matches.values()
                for seat in match.get("players", [])
            )
        return name in self.player_names

    async def player_name_exists_exact(self, name: str) -> bool:
        return await self.player_name_exists(name)

    async def list_known_player_names(self) -> set[str]:
        if self.matches:
            return {
                seat["player_name"]
                for match in self.matches.values()
                for seat in match.get("players", [])
            }
        return set(self.player_names)

    async def get_player_match_count(self, name: str) -> int:
        return sum(
            1
            for match in self.matches.values()
            for seat in match.get("players", [])
            if seat["player_name"] == name
        )

    async def list_players_summary(self) -> list[dict]:
        stats: dict[str, dict[str, Any]] = {}
        for match in self.matches.values():
            for seat in match.get("players", []):
                name = seat["player_name"]
                item = stats.setdefault(
                    name,
                    {
                        "player_name": name,
                        "matches": 0,
                        "wins": 0,
                        "place_sum": 0,
                        "last_match_date": "",
                    },
                )
                item["matches"] += 1
                if seat["final_place"] == 1:
                    item["wins"] += 1
                item["place_sum"] += seat["final_place"]
                item["last_match_date"] = max(
                    item["last_match_date"], str(match["match_date"])
                )
        return [
            {
                "player_name": item["player_name"],
                "matches": item["matches"],
                "wins": item["wins"],
                "win_rate": round(item["wins"] / item["matches"] * 100, 1),
                "avg_place": round(item["place_sum"] / item["matches"], 2),
                "last_match_date": item["last_match_date"],
            }
            for item in stats.values()
        ]

    async def merge_preview(
        self, from_name: str, to_name: str
    ) -> tuple[list[dict], list[dict]]:
        affected = []
        conflicts = []
        for match in self.matches.values():
            players = match.get("players", [])
            has_from = [s for s in players if s["player_name"] == from_name]
            has_to = any(s["player_name"] == to_name for s in players)
            for seat in has_from:
                affected.append(
                    {
                        "match_id": match["match_id"],
                        "seat": seat["seat"],
                        "season": match["season"],
                        "match_date": match["match_date"],
                    }
                )
            if has_from and has_to:
                conflicts.append(
                    {
                        "match_id": match["match_id"],
                        "match_date": match["match_date"],
                    }
                )
        return affected, conflicts

    async def merge_execute_rows(self, from_name: str, to_name: str) -> list[dict]:
        snapshot = []
        for match in self.matches.values():
            for seat in match.get("players", []):
                if seat["player_name"] == from_name:
                    snapshot.append(
                        {
                            "match_id": match["match_id"],
                            "seat": seat["seat"],
                            "old_name": from_name,
                        }
                    )
                    seat["player_name"] = to_name
        return snapshot

    async def match_exists(self, match_id: str) -> bool:
        return match_id in self.matches

    async def get_match_for_update(self, match_id: str) -> dict | None:
        return self.matches.get(match_id)

    async def get_match(self, match_id: str) -> dict | None:
        return self.matches.get(match_id)

    async def insert_match(self, header: dict, seats: list[dict]) -> None:
        self.matches[header["match_id"]] = {**header, "players": seats}

    async def update_match_row(self, match_id: str, header: dict) -> None:
        self.matches[match_id] = {**header, "players": []}

    async def delete_match_seats(self, match_id: str) -> None:
        pass

    async def insert_match_seats(self, match_id: str, seats: list[dict]) -> None:
        self.matches[match_id]["players"] = seats

    async def restore_player_rows(
        self, expected_current_name: str, rows: list[dict]
    ) -> tuple[int, int]:
        self.restored_calls.append((expected_current_name, rows))
        # 模拟库内现名为 "乙" 的座位可以被成功还原
        restored = sum(
            1 for row in rows if row.get("current_in_db") == expected_current_name
        )
        skipped = len(rows) - restored
        return restored, skipped


class _FakeIngestRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.rows: dict[str, dict] = {}

    async def get_staging(self, match_id: str) -> dict | None:
        row = self.rows.get(match_id)
        if not row:
            return None
        return {**row, "seats": json.loads(json.dumps(row["seats"]))}

    async def update_staging_seats(
        self, match_id: str, seats: list[dict], has_warning: int
    ) -> None:
        self.rows[match_id]["seats"] = seats
        self.rows[match_id]["has_warning"] = has_warning

    async def count_pending_player_hits(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.rows.values():
            if row.get("status", "pending") != "pending":
                continue
            for name in {s["player_name"] for s in row["seats"]}:
                counts[name] = counts.get(name, 0) + 1
        return counts

    async def rename_pending_player(
        self, from_name: str, to_name: str, known_players: set[str]
    ) -> int:
        updated = 0
        for row in self.rows.values():
            if row.get("status", "pending") != "pending":
                continue
            changed = False
            for seat in row["seats"]:
                if seat["player_name"] != from_name:
                    continue
                seat["player_name"] = to_name
                warnings = [
                    w
                    for w in seat.get("warnings", [])
                    if w not in NAME_RESOLUTION_WARNINGS
                ]
                if to_name not in known_players:
                    warnings.append("new_player")
                seat["warnings"] = warnings
                changed = True
            if changed:
                row["has_warning"] = sync_duplicate_warnings(row["seats"])
                updated += 1
        return updated


class _FakeAliasRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.aliases: dict[str, dict[str, str]] = {}

    async def list_aliases(self, keyword: str = "") -> list[dict]:
        return list(self.aliases.values())

    async def get_alias(self, alias_name: str) -> dict | None:
        row = self.aliases.get(alias_name)
        return dict(row) if row is not None else None

    async def delete_alias(self, alias_name: str) -> None:
        self.aliases.pop(alias_name, None)

    async def list_aliases_pointing_to(self, canonical_name: str) -> list[dict]:
        return [
            dict(row)
            for row in self.aliases.values()
            if row["canonical_name"] == canonical_name
        ]

    async def upsert_alias(
        self, alias_name: str, canonical_name: str, note: str = ""
    ) -> None:
        self.aliases[alias_name] = {
            "alias_name": alias_name,
            "canonical_name": canonical_name,
            "note": note,
        }

    async def redirect_canonical_name(
        self, from_name: str, to_name: str
    ) -> tuple[int, int]:
        self_removed = 0
        updated = 0
        if to_name in self.aliases and self.aliases[to_name]["canonical_name"] == from_name:
            del self.aliases[to_name]
            self_removed = 1
        for row in self.aliases.values():
            if row["canonical_name"] == from_name:
                row["canonical_name"] = to_name
                updated += 1
        return updated, self_removed


class _FakeAuditRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.logs: dict[int, dict] = {}
        self.written: list[dict] = []

    async def get_log(self, log_id: int) -> dict | None:
        return self.logs.get(log_id)

    async def write_log_now(self, **kwargs: Any) -> None:
        self.written.append(kwargs)


class AdminPhase2UnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.auth = AdminAuthContext(username="admin", csrf_token="t", ip="127.0.0.1")

    def test_resolve_season_exact_hour_with_open_end_time(self) -> None:
        """S1 未封口（end_time=None）且 S2 已开启时，18 点整及之后必须精准落入 S2"""
        windows = [
            {
                "season_code": "S2",
                "start_time": "2026-12-01T18:00:00",
                "end_time": None,
            },
            {
                "season_code": "S1",
                "start_time": "2026-10-01T00:00:00",
                "end_time": None,
            },
        ]
        self.assertEqual(resolve_season_for_match(windows, "2026-12-01", 17), "S1")
        self.assertEqual(resolve_season_for_match(windows, "2026-12-01", 18), "S2")
        self.assertIsNone(resolve_season_for_match(windows, "2026-09-30", 23))

    async def test_assign_seat_match_scope_clears_warnings_and_recalculates(
        self,
    ) -> None:
        """仅本场指认：清除名字解析类警告；改出同场重名时必须重算 duplicated_in_match"""
        dw_repo = _FakeDWRepo()
        ingest_repo = _FakeIngestRepo()
        audit_repo = _FakeAuditRepo()
        service = AdminIngestService(
            dw_repo,
            ingest_repo,
            audit_repo,
        )

        # 构造一条含 ambiguous_name 警告的待审对局（座位一律保留原始昵称）
        base_seats = [
            {
                "seat": 1,
                "player_name": "小号X",
                "lord_name": "阿离",
                "final_place": 1,
                "source": "kept",
                "warnings": ["ambiguous_name", "new_player"],
            },
            *[
                {
                    "seat": idx,
                    "player_name": name,
                    "lord_name": "镜",
                    "final_place": idx,
                    "source": "direct",
                    "warnings": [],
                }
                for idx, name in enumerate(["丙", "丁", "戊", "己", "乙"], start=2)
            ],
        ]
        ingest_repo.rows["m1"] = {
            "match_id": "m1",
            "status": "pending",
            "season": "S1",
            "match_date": "2026-12-01",
            "slot_hour": 17,
            "banned_faction": None,
            "raw_seats": [],
            "seats": json.loads(json.dumps(base_seats)),
            "has_warning": 1,
        }

        # 第一次：把 1 号位小号X 指认为「甲」
        res = await service.assign_seat("m1", 1, "甲", self.auth)
        seat = ingest_repo.rows["m1"]["seats"][0]
        self.assertEqual(seat["player_name"], "甲")
        self.assertEqual(seat["source"], "manual")
        self.assertEqual(seat["warnings"], [])
        # 改动痕迹锁定：基准名与首次改动前名字均为「小号X」
        self.assertEqual(seat["origin_name"], "小号X")
        self.assertEqual(seat["assigned_from"], "小号X")
        self.assertEqual(ingest_repo.rows["m1"]["has_warning"], 0)
        self.assertEqual(res["player_name"], "甲")

        # 第二次：改指为「乙」（乙在本场 6 号位也在，应触发同场重名告警）
        await service.assign_seat("m1", 1, "乙", self.auth)
        seat = ingest_repo.rows["m1"]["seats"][0]
        self.assertIn("duplicated_in_match", seat["warnings"])
        self.assertEqual(ingest_repo.rows["m1"]["has_warning"], 1)
        # 痕迹不被二次指认覆盖
        self.assertEqual(seat["origin_name"], "小号X")

        # 指认必须留下审计轨迹
        self.assertEqual(audit_repo.written[-1]["action"], "ingest.assign")

    async def test_build_staging_rejects_oversized_match_id(self) -> None:
        """超过 dw 表列宽 MAX_MATCH_ID_LENGTH (20) 的外部对局编号不得静默进暂存"""
        service = AdminIngestService(
            _FakeDWRepo(),
            _FakeIngestRepo(),
            _FakeAuditRepo(),
        )
        detail = {
            "match": {
                "match_key": "2026-12-01T20-" + "超长模式名称" * 4,
                "match_date": "2026-12-01",
                "slot_hour": 20,
            },
            "players": [],
        }
        self.assertEqual(MAX_MATCH_ID_LENGTH, 20)
        with self.assertRaises(FoxminerClientError):
            await service._build_staging_row(
                detail["match"]["match_key"],
                detail,
                name_index={},
                known_player_names=set(),
                season_windows=[],
                lords=set(),
                factions=set(),
            )

    async def test_build_staging_keeps_raw_names_with_warnings(self) -> None:
        """采集必须保留原始昵称：曾用名不改写、同名多人标警、新选手标警、本名 direct"""
        service = AdminIngestService(
            _FakeDWRepo(),
            _FakeIngestRepo(),
            _FakeAuditRepo(),
        )
        detail = {
            "match": {
                "match_key": "m-keep",
                "match_date": "2026-12-01",
                "slot_hour": 20,
            },
            "players": [
                # 曾用名：identity 目录唯一归属到「甲」但当前名不是它，必须按名保留
                {"name": "小号X", "character_name": "阿离", "rank": 1},
                # 同名多人：两位选手都用过「大众名」
                {"name": "大众名", "character_name": "镜", "rank": 2},
                # 查无此人
                {"name": "路人Z", "character_name": "白歌", "rank": 3},
                # dw 库外新选手（站点当前名，目录唯一归属本人）
                {"name": "新仔", "character_name": "马可", "rank": 4},
                # 普通已收录选手：本名 + dw 有记录 -> direct 无警告
                {"name": "乙", "character_name": "香香", "rank": 5},
                {"name": "丙", "character_name": "玉环", "rank": 6},
            ],
        }
        name_index = {
            "小号X": [{"name": "甲", "old_names": ["小号X"]}],
            "大众名": [{"name": "甲"}, {"name": "乙"}],
            "新仔": [{"name": "新仔"}],
            "乙": [{"name": "乙"}],
            "丙": [{"name": "丙"}],
        }
        known_player_names = {"乙", "丙"}
        staging = await service._build_staging_row(
            "m-keep",
            detail,
            name_index=name_index,
            known_player_names=known_player_names,
            season_windows=[
                {"season_code": "S2", "start_time": "2026-12-01T18:00:00", "end_time": None}
            ],
            lords={"阿离", "镜", "白歌", "马可", "香香", "玉环"},
            factions=set(),
        )
        seats = {seat["seat"]: seat for seat in staging["seats"]}
        # 1 号位：曾用名不改写为「甲」，按名保留且不带名字警告（归属唯一，人工辨别）
        self.assertEqual(seats[1]["player_name"], "小号X")
        self.assertEqual(seats[1]["source"], "kept")
        self.assertEqual(seats[1]["warnings"], ["new_player"])
        # 2 号位：同名多人标警
        self.assertEqual(seats[2]["player_name"], "大众名")
        self.assertIn("ambiguous_name", seats[2]["warnings"])
        self.assertEqual(seats[2]["source"], "kept")
        # 3 号位：查无此人 + 库外新选手
        self.assertIn("unmapped_name", seats[3]["warnings"])
        self.assertIn("new_player", seats[3]["warnings"])
        # 4 号位：本名 direct，但 dw 无记录仍要标库外新选手
        self.assertEqual(seats[4]["source"], "direct")
        self.assertEqual(seats[4]["warnings"], ["new_player"])
        # 5 号位：已收录老选手无警告
        self.assertEqual(seats[5]["source"], "direct")
        self.assertEqual(seats[5]["warnings"], [])
        # 整场带警告
        self.assertEqual(staging["has_warning"], 1)
        # 原始席位清单与暂存席位一致留档
        self.assertEqual(
            [rs["raw_name"] for rs in staging["raw_seats"]],
            [seat["player_name"] for seat in staging["seats"]],
        )

    async def test_restore_player_merge_and_match_restore(self) -> None:
        """选手合并还原必须按 to_name 匹配现行记录，且 match.restore 必须可再次还原"""
        dw_repo = _FakeDWRepo()
        audit_repo = _FakeAuditRepo()
        service = AdminDWService(dw_repo, audit_repo)

        # 1) 测试 player.merge 还原：旧名=小号A, 目标现名=乙
        audit_repo.logs[10] = {
            "id": 10,
            "action": "player.merge",
            "target_type": "player",
            "target_id": "乙",
            "before_json": json.dumps(
                {
                    "from_name": "小号A",
                    "to_name": "乙",
                    "rows": [
                        {
                            "match_id": "m1",
                            "seat": 1,
                            "old_name": "小号A",
                            "current_in_db": "乙",
                        },
                        {
                            "match_id": "m2",
                            "seat": 2,
                            "old_name": "小号A",
                            "current_in_db": "丙",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
        }
        res = await service.restore_audit_log(10, self.auth)
        self.assertEqual(dw_repo.restored_calls[0][0], "乙")
        self.assertEqual(res["detail"], {"restored_rows": 1, "skipped_changed_rows": 1})

        # 2) 测试 match.restore 可再次还原，且缺失棋手时拦截
        dw_repo.matches["m3"] = {
            "match_id": "m3",
            "season": "S1",
            "match_date": "2026-12-01",
            "slot_hour": 20,
            "banned_faction": None,
            "players": [
                {
                    "seat": i,
                    "player_name": f"P{i}",
                    "lord_name": "阿离",
                    "final_place": i,
                }
                for i in range(1, 7)
            ],
        }
        audit_repo.logs[11] = {
            "id": 11,
            "action": "match.restore",
            "target_type": "match",
            "target_id": "m3",
            "before_json": json.dumps(
                {
                    "match_id": "m3",
                    "season": "S1",
                    "match_date": "2026-12-01",
                    "slot_hour": 20,
                    "banned_faction": None,
                    "players": [
                        {
                            "seat": i,
                            "player_name": f"Q{i}",
                            "lord_name": "不存在棋手",
                            "final_place": i,
                        }
                        for i in range(1, 7)
                    ],
                },
                ensure_ascii=False,
            ),
        }
        with self.assertRaises(HTTPException) as ctx:
            await service.restore_audit_log(11, self.auth)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("不存在棋手", str(ctx.exception.detail))

        # 补上棋手后应允许顺畅还原
        dw_repo.lords.add("不存在棋手")
        ok = await service.restore_audit_log(11, self.auth)
        self.assertTrue(ok["restored"])
        self.assertEqual(dw_repo.matches["m3"]["players"][0]["player_name"], "Q1")

    async def test_player_list_and_rename_with_alias_and_staging_sync(self) -> None:
        """参赛选手名单统计、直接改新名、映射自环清理与同场冲突拦截"""
        dw_repo = _FakeDWRepo()
        alias_repo = _FakeAliasRepo()
        ingest_repo = _FakeIngestRepo()
        audit_repo = _FakeAuditRepo()
        # 模拟生产环境同一 admin session（验证隐式事务不会冲突）
        ingest_repo.session = alias_repo.session
        service = AdminDWService(dw_repo, audit_repo, alias_repo, ingest_repo)

        dw_repo.matches["m1"] = {
            "match_id": "m1",
            "season": "S1",
            "match_date": "2026-12-05",
            "slot_hour": 20,
            "banned_faction": None,
            "players": [
                {"seat": 1, "player_name": "云深旧名", "lord_name": "阿离", "final_place": 1},
                {"seat": 2, "player_name": "乙", "lord_name": "镜", "final_place": 2},
                {"seat": 3, "player_name": "丙", "lord_name": "白歌", "final_place": 3},
                {"seat": 4, "player_name": "丁", "lord_name": "马可", "final_place": 4},
                {"seat": 5, "player_name": "戊", "lord_name": "香香", "final_place": 5},
                {"seat": 6, "player_name": "己", "lord_name": "玉环", "final_place": 6},
            ],
        }
        await alias_repo.upsert_alias("小号1", "云深旧名")
        await alias_repo.upsert_alias("云深2026", "云深旧名")
        ingest_repo.rows["m_pending"] = {
            "match_id": "m_pending",
            "status": "pending",
            "has_warning": 0,
            "seats": [
                {"seat": 1, "player_name": "云深旧名", "lord_name": "阿离", "warnings": []},
                {"seat": 2, "player_name": "丙", "lord_name": "镜", "warnings": []},
            ],
        }

        # 1) 列表应展示聚合统计、关联曾用名与待审命中数
        page = await service.list_players(sort_by="matches_asc")
        self.assertEqual(page["total_players"], 6)
        self.assertEqual(page["low_match_players"], 6)
        target_row = next(r for r in page["rows"] if r["player_name"] == "云深旧名")
        self.assertEqual(target_row["wins"], 1)
        self.assertEqual(target_row["pending_hits"], 1)
        self.assertEqual(sorted(target_row["aliases"]), ["云深2026", "小号1"])

        # 2) 改名预检：目标是库外新名 -> rename 模式
        preview = await service.rename_player_preview("云深旧名", "云深2026")
        self.assertEqual(preview["mode"], "rename")
        self.assertEqual(preview["affected_count"], 1)
        self.assertEqual(preview["alias_count"], 2)
        self.assertEqual(preview["pending_hits"], 1)
        self.assertFalse(preview["has_conflict"])

        # 3) 执行改名：dw 座位改名 + 清理自环(云深2026->云深旧名) + 重定向小号1 + 保留原名映射 + 刷新待审
        res = await service.rename_player_execute(
            "云深旧名",
            "云深2026",
            sync_aliases=True,
            keep_alias=True,
            sync_staging=True,
            auth=self.auth,
        )
        self.assertEqual(res["mode"], "rename")
        self.assertEqual(res["merged_rows"], 1)
        self.assertEqual(res["alias_updated"], 1)
        self.assertEqual(res["staging_updated"], 1)
        self.assertEqual(dw_repo.matches["m1"]["players"][0]["player_name"], "云深2026")
        self.assertEqual(alias_repo.aliases["小号1"]["canonical_name"], "云深2026")
        self.assertEqual(alias_repo.aliases["云深旧名"]["canonical_name"], "云深2026")
        self.assertEqual(
            ingest_repo.rows["m_pending"]["seats"][0]["player_name"], "云深2026"
        )
        self.assertEqual(audit_repo.written[-1]["action"], "player.rename")

        # 4) 合并同场冲突检测（m1 中 云深2026 与 乙 同场）
        conflict_preview = await service.rename_player_preview("云深2026", "乙")
        self.assertEqual(conflict_preview["mode"], "merge")
        self.assertTrue(conflict_preview["has_conflict"])
        with self.assertRaises(HTTPException) as ctx:
            await service.rename_player_execute(
                "云深2026", "乙", auth=self.auth
            )
        self.assertEqual(ctx.exception.status_code, 409)

        # 5) 审计流水支持一键还原 player.rename（含映射表回滚）
        rename_audit = audit_repo.written[-1]
        audit_repo.logs[99] = {
            "id": 99,
            "action": rename_audit["action"],
            "target_type": "player",
            "target_id": "云深2026",
            "before_json": json.dumps(
                {
                    **rename_audit["before"],
                    "rows": [
                        {
                            "match_id": "m1",
                            "seat": 1,
                            "old_name": "云深旧名",
                            "current_in_db": "云深2026",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
        }
        restored = await service.restore_audit_log(99, self.auth)
        self.assertTrue(restored["restored"])
        self.assertEqual(restored["action"], "player.rename.restore")
        self.assertEqual(restored["detail"]["restored_aliases"], 3)
        self.assertNotIn("云深旧名", alias_repo.aliases)
        self.assertEqual(alias_repo.aliases["小号1"]["canonical_name"], "云深旧名")
        self.assertEqual(alias_repo.aliases["云深2026"]["canonical_name"], "云深旧名")

        # 6) 纯改大小写（即使 player_name_exists 大小写不敏感也不误判冲突）
        dw_repo.matches["m1"]["players"][1]["player_name"] = "xiao"
        case_preview = await service.rename_player_preview("xiao", "Xiao")
        self.assertEqual(case_preview["mode"], "rename")
        self.assertFalse(case_preview["has_conflict"])
        case_res = await service.rename_player_execute("xiao", "Xiao", auth=self.auth)
        self.assertEqual(case_res["mode"], "rename")
        self.assertEqual(dw_repo.matches["m1"]["players"][1]["player_name"], "Xiao")


if __name__ == "__main__":
    unittest.main()
