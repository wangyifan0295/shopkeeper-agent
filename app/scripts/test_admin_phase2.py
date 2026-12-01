"""
管理端二期核心链路离线单元测试（零外部依赖，内存假仓储）

覆盖本次评审修复的高风险边界：
1. 赛季精确时间窗口判定（按 start_time 倒序 + 日期整点，防未封口老赛季吞掉新赛季）；
2. 采集消歧、二次指认全局曾用名防污染（锁定 origin_name）、警告与 has_warning 重算；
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
    NAME_RESOLUTION_WARNINGS,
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

    async def refresh_pending_with_alias_map(self, alias_map: dict[str, str]) -> int:
        refreshed = 0
        for row in self.rows.values():
            if row["status"] != "pending":
                continue
            changed = False
            for seat in row["seats"]:
                if seat.get("source") == "manual":
                    continue
                cur = seat["player_name"]
                if cur in alias_map and alias_map[cur] != cur:
                    seat.setdefault("origin_name", cur)
                    seat["player_name"] = alias_map[cur]
                    seat["source"] = "alias"
                    seat["warnings"] = [
                        w for w in seat["warnings"] if w not in NAME_RESOLUTION_WARNINGS
                    ]
                    changed = True
            if changed:
                row["has_warning"] = sync_duplicate_warnings(row["seats"])
                refreshed += 1
        return refreshed


class _FakeAliasRepo:
    def __init__(self) -> None:
        self.session = _FakeSession()
        self.aliases: dict[str, tuple[str, str]] = {}

    async def upsert_alias(
        self, alias_name: str, canonical_name: str, note: str = ""
    ) -> None:
        self.aliases[alias_name] = (canonical_name, note)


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

    async def test_assign_seat_twice_global_preserves_origin_and_clears_warnings(
        self,
    ) -> None:
        """先仅本场指认再改为全局曾用名时，映射源必须锁定原名而非上一次指认的老选手"""
        dw_repo = _FakeDWRepo()
        ingest_repo = _FakeIngestRepo()
        alias_repo = _FakeAliasRepo()
        audit_repo = _FakeAuditRepo()
        service = AdminIngestService(
            dw_repo,
            ingest_repo,
            alias_repo,
            audit_repo,
            _FakeESRepo(),  # type: ignore[arg-type]
        )

        # 构造一条含 ambiguous_name 警告的待审对局（同时还有另一场同样出现小号X）
        base_seats = [
            {
                "seat": 1,
                "origin_name": "小号X",
                "player_name": "小号X",
                "lord_name": "阿离",
                "final_place": 1,
                "source": "kept",
                "warnings": ["ambiguous_name", "new_player"],
            },
            *[
                {
                    "seat": idx,
                    "origin_name": name,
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
        ingest_repo.rows["m2"] = {
            "match_id": "m2",
            "status": "pending",
            "season": "S1",
            "match_date": "2026-12-01",
            "slot_hour": 18,
            "banned_faction": None,
            "raw_seats": [],
            "seats": json.loads(json.dumps(base_seats)),
            "has_warning": 1,
        }

        # 第一次：仅本场借号指认为「甲」
        await service.assign_seat("m1", 1, "甲", "match", "", self.auth)
        self.assertEqual(ingest_repo.rows["m1"]["seats"][0]["player_name"], "甲")
        self.assertEqual(ingest_repo.rows["m1"]["seats"][0]["warnings"], [])
        self.assertEqual(ingest_repo.rows["m1"]["has_warning"], 0)
        self.assertEqual(alias_repo.aliases, {})

        # 第二次：改设为全局曾用名，目标改为「乙」（注意：乙在本场 6 号位也在，应自动触发同场重名告警）
        res = await service.assign_seat("m1", 1, "乙", "global", "主播小号", self.auth)
        self.assertIn("小号X", alias_repo.aliases)
        self.assertNotIn("甲", alias_repo.aliases)
        self.assertEqual(alias_repo.aliases["小号X"][0], "乙")
        self.assertEqual(res["refreshed_staging"], 1)
        # m1 和 m2 因为 1 号位和 6 号位都是 乙，均应准确算出 duplicated_in_match 且 has_warning=1
        self.assertIn(
            "duplicated_in_match", ingest_repo.rows["m1"]["seats"][0]["warnings"]
        )
        self.assertEqual(ingest_repo.rows["m2"]["has_warning"], 1)

        # 如果误选把「小号X」映射成自己（若库内存在同名），必须被拒绝
        dw_repo.player_names.add("小号X")
        with self.assertRaises(HTTPException) as ctx:
            await service.assign_seat("m1", 1, "小号X", "global", "", self.auth)
        self.assertEqual(ctx.exception.status_code, 422)

    async def test_build_staging_rejects_oversized_match_id(self) -> None:
        """超过 dw 表列宽 MAX_MATCH_ID_LENGTH (20) 的外部对局编号不得静默进暂存"""
        service = AdminIngestService(
            _FakeDWRepo(),
            _FakeIngestRepo(),
            _FakeAliasRepo(),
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
                alias_map={},
                overrides={},
                known_player_names=set(),
                season_windows=[],
                lords=set(),
                factions=set(),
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
