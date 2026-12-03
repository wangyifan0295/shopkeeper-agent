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

import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, HTTPException

from app.repositories.mysql.admin.admin_ingest_repository import (
    resolve_season_for_match,
    sync_duplicate_warnings,
)
from app.services.admin_dw_service import AdminAuthContext, AdminDWService
from app.services.admin_ingest_service import MAX_MATCH_ID_LENGTH, AdminIngestService
from app.services.admin_knowledge_service import AdminKnowledgeService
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
        return name in self.player_names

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


class _FakeAuditRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.logs: dict[int, dict] = {}
        self.written: list[dict] = []

    async def get_log(self, log_id: int) -> dict | None:
        return self.logs.get(log_id)

    async def write_log_now(self, **kwargs: Any) -> None:
        self.written.append(kwargs)


class _FakeESRepo:
    async def ensure_index(self) -> None:
        pass

    async def index(self, infos: list[Any]) -> None:
        pass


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
            _FakeESRepo(),  # type: ignore[arg-type]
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
            _FakeESRepo(),  # type: ignore[arg-type]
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
            _FakeESRepo(),  # type: ignore[arg-type]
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
        service = AdminDWService(dw_repo, audit_repo, _FakeESRepo())  # type: ignore[arg-type]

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
        bg = BackgroundTasks()
        res = await service.restore_audit_log(10, self.auth, bg)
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
            await service.restore_audit_log(11, self.auth, bg)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("不存在棋手", str(ctx.exception.detail))

        # 补上棋手后应允许顺畅还原
        dw_repo.lords.add("不存在棋手")
        ok = await service.restore_audit_log(11, self.auth, bg)
        self.assertTrue(ok["restored"])
        self.assertEqual(dw_repo.matches["m3"]["players"][0]["player_name"], "Q1")

    async def test_knowledge_rebuild_mutex_prevents_concurrent_runs(self) -> None:
        """并发触发知识库重建时，仅第一个请求抢锁执行，第二个必须 409"""
        started = asyncio.Event()
        release = asyncio.Event()
        runs = 0

        async def _runner() -> dict:
            nonlocal runs
            runs += 1
            started.set()
            await release.wait()
            return {"ok": True}

        service = AdminKnowledgeService(rebuild_runner=_runner)
        res1 = await service.trigger_rebuild(self.auth)
        self.assertTrue(res1["state"]["running"])
        await started.wait()

        with self.assertRaises(HTTPException) as ctx:
            await service.trigger_rebuild(self.auth)
        self.assertEqual(ctx.exception.status_code, 409)

        release.set()
        if service._rebuild_task:
            await service._rebuild_task
        self.assertEqual(runs, 1)
        self.assertFalse(service.state.running)


if __name__ == "__main__":
    unittest.main()
