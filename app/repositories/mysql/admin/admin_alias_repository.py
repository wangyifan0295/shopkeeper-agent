"""
管理端选手曾用名映射仓储

负责 admin.player_alias_map 表的增删改查：
- 曾用名 / 小号 -> 标准入库选手名 的全局映射字典；
- 采集审核链路在暂存与入库前用它做第二层名字消歧；
- 提供把本地存量账本 canonical-renames.json 一次性导入的能力。
"""

import json
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# 项目根目录下的存量改名账本（data/ 目录已被 gitignore，仅本地存在）
# parents：[0]=admin [1]=mysql [2]=repositories [3]=app [4]=项目根
LEDGER_DIR = Path(__file__).resolve().parents[4] / "data" / "foxminer-data"
CANONICAL_RENAMES_PATH = LEDGER_DIR / "canonical-renames.json"


class AdminAliasRepository:
    """选手全局曾用名映射的读写仓储"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_aliases(self, keyword: str = "") -> list[dict]:
        """全部映射规则，支持按曾用名或标准名关键词过滤"""
        where = ""
        params: dict[str, str] = {}
        if keyword:
            where = "where alias_name like :kw or canonical_name like :kw"
            params["kw"] = f"%{keyword}%"
        rows = (
            (
                await self.session.execute(
                    text(
                        f"select alias_name, canonical_name, note, updated_at "
                        f"from player_alias_map {where} "
                        f"order by canonical_name asc, alias_name asc"
                    ),
                    params,
                )
            )
            .mappings()
            .fetchall()
        )
        return [dict(row) for row in rows]

    async def upsert_alias(
        self, alias_name: str, canonical_name: str, note: str = ""
    ) -> None:
        """新增或覆盖一条映射（同名曾用名以最新规则为准）"""
        await self.session.execute(
            text(
                "insert into player_alias_map (alias_name, canonical_name, note) "
                "values (:alias_name, :canonical_name, :note) "
                "on duplicate key update canonical_name = :canonical_name, "
                "note = :note"
            ),
            {
                "alias_name": alias_name,
                "canonical_name": canonical_name,
                "note": note,
            },
        )

    async def delete_alias(self, alias_name: str) -> None:
        await self.session.execute(
            text("delete from player_alias_map where alias_name = :name"),
            {"name": alias_name},
        )

    async def load_alias_map(self) -> dict[str, str]:
        """整表载入为 {曾用名: 标准名} 字典，供采集消歧批量应用"""
        rows = await self.session.execute(
            text("select alias_name, canonical_name from player_alias_map")
        )
        return {row[0]: row[1] for row in rows.fetchall()}

    async def import_local_ledger(self) -> dict:
        """
        一次性导入本地存量账本 canonical-renames.json 的映射规则。

        账本由此前命令行核对流程维护，键为站点自动归一后的当前名，
        值为默认入库名——与映射表「曾用名 -> 标准名」语义一致。
        已存在的规则以账本为准覆盖，返回导入统计。
        """
        if not CANONICAL_RENAMES_PATH.exists():
            raise FileNotFoundError(
                f"未找到本地存量账本 {CANONICAL_RENAMES_PATH}，"
                "请确认 data/foxminer-data 目录仍在项目根下"
            )
        ledger = json.loads(CANONICAL_RENAMES_PATH.read_text(encoding="utf-8"))
        renames: dict[str, str] = ledger.get("renames", {})

        imported = 0
        skipped = 0
        for alias, canonical in renames.items():
            alias = str(alias).strip()[:50]
            canonical = str(canonical).strip()[:50]
            # 自映射没有消歧价值，跳过
            if not alias or not canonical or alias == canonical:
                skipped += 1
                continue
            await self.upsert_alias(alias, canonical, note="自本地存量账本导入")
            imported += 1
        return {"imported": imported, "skipped": skipped}
