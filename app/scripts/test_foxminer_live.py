"""
foxminer 实时快照归一化离线单元测试（零外部依赖，不发 HTTP）

fixture 取自 2026-12-03 对 https://foxminer.icu/api/live/current 的实测抓取：
1. 非比赛时段 waiting 返回（无快照字段）；
2. 投注窗口内、名单已出但棋手尚未识别（character_observed_at 为 null）；
3. 棋手识别完成的全量快照（含禁用阵营）；
4. 结构异常 / 字段缺失的容错降级；
5. admin.player_alias_map 逐字符精确转换（命中 / 不模糊 / 自映射 / 降级）；
6. position 座位对齐（乱序 / 冲突 / 缺失 / 超量）。

用法：
    uv run python -m unittest app/scripts/test_foxminer_live.py
"""

import unittest

from app.services.foxminer_client import FoxminerClientError
from app.services.foxminer_live_service import normalize_live_payload


def _live_names_only_payload() -> dict:
    """开赛约 1 分钟：6 席名单与倍率已识别，棋手未识别"""
    return {
        "status": "live",
        "mode": "钻石狂潮",
        "event_id": "2026-12-03T15:00:00+08:00|钻石狂潮",
        "captured_at": "2026-12-03T15:01:17+08:00",
        "players": [
            {"position": 1, "name": "抖音挽雾聆风", "payout_rate": 1.6},
            {"position": 2, "name": "抖音浅薄清淡", "payout_rate": 8.5},
            {"position": 3, "name": "不舍梦醒", "payout_rate": 11.7},
            {"position": 4, "name": "朝风花铃", "payout_rate": 11.5},
            {"position": 5, "name": "不淑", "payout_rate": 12.2},
            {"position": 6, "name": "夕阳阳", "payout_rate": 12.6},
        ],
        "character_observed_at": None,
        "disabled_faction": None,
    }


def _live_full_payload() -> dict:
    """开赛约 2.5 分钟：棋手与禁用阵营均已识别"""
    payload = _live_names_only_payload()
    payload["captured_at"] = "2026-12-03T15:02:35+08:00"
    payload["disabled_faction"] = "日落海"
    payload["character_observed_at"] = "2026-12-03T15:01:37+08:00"
    payload["players"] = [
        {"position": 1, "name": "抖音挽雾聆风", "character_name": "玉环"},
        {"position": 2, "name": "抖音浅薄清淡", "character_name": "乔汐"},
        {"position": 3, "name": "不舍梦醒", "character_name": "马可"},
        {"position": 4, "name": "朝风花铃", "character_name": "常小娥"},
        {"position": 5, "name": "不淑", "character_name": "白歌"},
        {"position": 6, "name": "夕阳阳", "character_name": "乔汐"},
    ]
    return payload


class NormalizeLivePayloadTest(unittest.TestCase):
    def test_waiting_payload_normalizes_to_empty(self) -> None:
        result = normalize_live_payload({
            "status": "waiting",
            "heartbeat_at": "2026-12-03T06:53:04+00:00",
            "monitor": {"status": "running", "reason": "preflight"},
        })

        self.assertEqual(result["status"], "waiting")
        self.assertIsNone(result["mode"])
        self.assertIsNone(result["event_start"])
        self.assertIsNone(result["disabled_faction"])
        self.assertFalse(result["characters_ready"])
        self.assertEqual(result["players"], [])

    def test_names_only_keeps_lords_empty(self) -> None:
        result = normalize_live_payload(_live_names_only_payload())

        self.assertEqual(result["status"], "live")
        self.assertEqual(result["mode"], "钻石狂潮")
        self.assertEqual(result["event_start"], "2026-12-03T15:00:00+08:00")
        self.assertFalse(result["characters_ready"])
        self.assertEqual(len(result["players"]), 6)
        # 棋手未识别：座位保留、lord 置空，前端提示稍后再拉
        self.assertEqual(
            result["players"][0],
            {"seat": 1, "name": "抖音挽雾聆风", "raw_name": "抖音挽雾聆风",
             "mapped": False, "lord": None},
        )
        self.assertTrue(all(row["lord"] is None for row in result["players"]))

    def test_full_payload_maps_lords_and_faction(self) -> None:
        result = normalize_live_payload(_live_full_payload())

        self.assertTrue(result["characters_ready"])
        self.assertEqual(result["disabled_faction"], "日落海")
        self.assertEqual(
            [(row["seat"], row["name"], row["lord"]) for row in result["players"]],
            [
                (1, "抖音挽雾聆风", "玉环"),
                (2, "抖音浅薄清淡", "乔汐"),
                (3, "不舍梦醒", "马可"),
                (4, "朝风花铃", "常小娥"),
                (5, "不淑", "白歌"),
                (6, "夕阳阳", "乔汐"),
            ],
        )

    def test_non_dict_payload_raises(self) -> None:
        with self.assertRaises(FoxminerClientError):
            normalize_live_payload(["not", "a", "dict"])

    def test_malformed_players_degrades_to_empty(self) -> None:
        # live 状态但 players 结构损坏：不抛错，降级为空名单
        result = normalize_live_payload({"status": "live", "players": "broken"})

        self.assertEqual(result["status"], "live")
        self.assertEqual(result["players"], [])

    def test_blank_and_invalid_rows_are_skipped(self) -> None:
        payload = _live_names_only_payload()
        payload["players"] = [
            {"position": 1, "name": "  "},
            {"position": 2, "name": "不舍梦醒"},
            "not-a-dict",
            {"position": 4},
        ]
        result = normalize_live_payload(payload)

        # 空名 / 非法行剔除；合法行按自带 position=2 落座
        self.assertEqual(
            result["players"],
            [{"seat": 2, "name": "不舍梦醒", "raw_name": "不舍梦醒",
              "mapped": False, "lord": None}],
        )

    def test_recent_status_passes_through(self) -> None:
        # 已开赛但数据仍在保留期（recent）：允许回填供事后复盘
        payload = _live_full_payload()
        payload["status"] = "recent"

        result = normalize_live_payload(payload)

        self.assertEqual(result["status"], "recent")
        self.assertEqual(len(result["players"]), 6)

    def test_wanxiang_brand_alias_normalized(self) -> None:
        # foxminer 站内偶用品牌名「万象棋」标注万象大赛场次，需归一
        payload = _live_full_payload()
        payload["mode"] = "万象棋"
        payload["event_id"] = "2026-12-03T16:00:00+08:00|万象棋"

        result = normalize_live_payload(payload)

        self.assertEqual(result["mode"], "万象大赛")
        self.assertEqual(result["event_start"], "2026-12-03T16:00:00+08:00")


class AliasMapConversionTest(unittest.TestCase):
    """admin.player_alias_map 逐字符精确转换规则"""

    def test_exact_match_converts_name(self) -> None:
        # 精确命中：曾用名 -> 标准名，raw_name 保留原始值
        result = normalize_live_payload(
            _live_full_payload(), {"不舍梦醒": "不舍"}
        )

        seat3 = result["players"][2]
        self.assertEqual(seat3["name"], "不舍")
        self.assertEqual(seat3["raw_name"], "不舍梦醒")
        self.assertTrue(seat3["mapped"])
        # 未命中的席位保持原名、mapped=False
        self.assertEqual(result["players"][0]["name"], "抖音挽雾聆风")
        self.assertFalse(result["players"][0]["mapped"])

    def test_no_fuzzy_matching(self) -> None:
        # 大小写不同 / 子串 / 前后缀多字，全部不转换
        payload = _live_names_only_payload()
        payload["players"] = [
            {"position": 1, "name": "ABC"},
            {"position": 2, "name": "不舍梦醒吧"},
            {"position": 3, "name": "梦醒"},
        ]
        result = normalize_live_payload(
            payload, {"abc": "标准甲", "不舍梦醒": "不舍", "不舍梦醒 ": "标准乙"}
        )

        # "ABC" 与键 "abc" 大小写不等；"不舍梦醒吧"/"梦醒" 是子串关系均不命中
        for row in result["players"]:
            self.assertFalse(row["mapped"])
            self.assertEqual(row["name"], row["raw_name"])

    def test_self_map_not_counted(self) -> None:
        # 自映射（标准名与曾用名相同）等价于未命中，避免「已转换」计数失真
        result = normalize_live_payload(
            _live_full_payload(), {"不舍梦醒": "不舍梦醒"}
        )

        seat3 = result["players"][2]
        self.assertEqual(seat3["name"], "不舍梦醒")
        self.assertFalse(seat3["mapped"])

    def test_blank_canonical_treated_as_miss(self) -> None:
        # 映射目标为空白视为无效规则，保留原始名
        result = normalize_live_payload(_live_full_payload(), {"不舍梦醒": "  "})

        self.assertEqual(result["players"][2]["name"], "不舍梦醒")
        self.assertFalse(result["players"][2]["mapped"])

    def test_none_map_keeps_raw_names(self) -> None:
        # 不传映射表（admin 库降级场景）：全部原样保留
        result = normalize_live_payload(_live_full_payload())

        self.assertTrue(all(row["name"] == row["raw_name"] for row in result["players"]))
        self.assertTrue(all(not row["mapped"] for row in result["players"]))


class SeatAlignmentTest(unittest.TestCase):
    """position 座位对齐：乱序 / 缺失 / 冲突 / 超量"""

    def test_out_of_order_positions_sorted_by_seat(self) -> None:
        # foxminer 返回乱序 position：座位按 position 落座并升序输出
        payload = _live_full_payload()
        payload["players"] = [
            {"position": 3, "name": "丙", "character_name": "玉环"},
            {"position": 1, "name": "甲", "character_name": "马可"},
            {"position": 2, "name": "乙", "character_name": "乔汐"},
            {"position": 6, "name": "己"},
            {"position": 5, "name": "戊"},
            {"position": 4, "name": "丁"},
        ]
        result = normalize_live_payload(payload)

        self.assertEqual(
            [(row["seat"], row["name"]) for row in result["players"]],
            [(1, "甲"), (2, "乙"), (3, "丙"), (4, "丁"), (5, "戊"), (6, "己")],
        )
        # 棋手跟着各自席位走，不因顺序错位
        self.assertEqual(result["players"][0]["lord"], "马可")
        self.assertEqual(result["players"][2]["lord"], "玉环")

    def test_duplicate_position_falls_back_to_next_free_seat(self) -> None:
        # position 冲突：第二个占位者顺延到第一个空座，防止覆盖
        payload = _live_full_payload()
        payload["players"] = [
            {"position": 1, "name": "甲"},
            {"position": 1, "name": "乙"},
            {"position": 2, "name": "丙"},
        ]
        result = normalize_live_payload(payload)

        self.assertEqual(
            [(row["seat"], row["name"]) for row in result["players"]],
            [(1, "甲"), (2, "乙"), (3, "丙")],
        )

    def test_invalid_position_falls_back(self) -> None:
        # position 越界 / 非整数 / 布尔：回退顺序补位
        payload = _live_full_payload()
        payload["players"] = [
            {"position": 9, "name": "甲"},
            {"position": "2", "name": "乙"},
            {"position": True, "name": "丙"},
        ]
        result = normalize_live_payload(payload)

        self.assertEqual(
            [(row["seat"], row["name"]) for row in result["players"]],
            [(1, "甲"), (2, "乙"), (3, "丙")],
        )

    def test_over_six_rows_truncated(self) -> None:
        # 超过 6 席的异常数据：只保留前 6 个合法席位
        payload = _live_full_payload()
        payload["players"] = [
            {"position": index, "name": f"选手{index}"} for index in range(1, 8)
        ]
        result = normalize_live_payload(payload)

        self.assertEqual(len(result["players"]), 6)
        self.assertEqual([row["seat"] for row in result["players"]], [1, 2, 3, 4, 5, 6])


class LoadAliasMapFallbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_admin_db_unavailable_degrades_to_empty(self) -> None:
        # 离线单测环境 admin 连接池未初始化（session_factory=None），
        # 命中容错分支应返回空映射而不是抛错
        from app.services.foxminer_live_service import _load_alias_map

        self.assertEqual(await _load_alias_map(), {})


if __name__ == "__main__":
    unittest.main()
