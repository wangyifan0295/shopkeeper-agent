"""
问数知识库在线运维服务（二期）

管理后台的 AI 问数知识库健康面板：
1. 三库状态概览：Meta MySQL（表/字段/指标登记数）、Qdrant（字段与指标
   向量点数）、Elasticsearch（值域词条数），任一存储不可达时标注 degraded；
2. 异步全量重建：复用 MetaKnowledgeService.build 的全量重建链路
   （reset_all / drop_collection / drop_index 后重建），由进程级互斥锁
   与冷却窗口保护，运行期间重复触发直接 409；最近一次执行状态可查询。

注意：全量重建期间问数召回会短暂不完整（先清空后重建），按钮配二次
确认，仅建议维表结构或口径描述变更后使用。
"""

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import HTTPException

from app.clients.es_client_manager import es_client_manager
from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.core.log import logger
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.meta.meta_mysql_repository import MetaMySQLRepository
from app.repositories.qdrant.column_qdrant_repository import ColumnQdrantRepository
from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository
from app.services.admin_dw_service import AdminAuthContext

# 元数据知识库源配置（meta_config.yaml 的绝对路径）
META_CONFIG_PATH = Path(__file__).resolve().parents[2] / "conf" / "meta_config.yaml"

# 重建冷却窗口：两次重建至少间隔 60 秒，防误触连点
REBUILD_COOLDOWN_SECONDS = 60


def list_metric_catalog() -> list[dict]:
    """只读浏览 meta_config.yaml 中的指标口径与别名（问数知识库运维面板用）

    解析失败时返回空列表并保留其余状态可用——口径浏览是辅助信息，
    不应因 YAML 改坏导致整个健康面板 500。
    """
    try:
        from omegaconf import OmegaConf

        config = OmegaConf.load(META_CONFIG_PATH)
        metrics = config.get("metrics") or []
        return [
            {
                "name": str(metric.get("name", "")),
                "description": str(metric.get("description", "")),
                "alias": [str(a) for a in (metric.get("alias") or [])],
            }
            for metric in metrics
        ]
    except Exception as exc:
        logger.warning(f"meta_config.yaml 指标口径解析失败：{exc}")
        return []


@dataclass
class RebuildState:
    """最近一次（或进行中）全量重建的执行状态"""

    running: bool = False
    last_started_at: float | None = None
    last_finished_at: float | None = None
    last_duration_seconds: float | None = None
    last_error: str | None = None
    last_triggered_by: str = ""
    detail: dict[str, Any] = field(default_factory=dict)


class AdminKnowledgeService:
    """知识库状态概览与受保护的全量重建编排"""

    def __init__(self, rebuild_runner: Callable[[], Awaitable[dict]]):
        # rebuild_runner: 无参协程，由依赖装配注入完整 MetaKnowledgeService.build 流程
        self._rebuild_runner = rebuild_runner
        self._rebuild_lock = asyncio.Lock()
        # 后台重建任务的强引用（asyncio 仅弱引用运行中任务，防止被 GC 中断）
        self._rebuild_task: asyncio.Task | None = None
        self.state = RebuildState()

    # ==================== 三库状态概览 ====================

    async def get_status(self) -> dict:
        """Meta MySQL / Qdrant / ES 三处存储的规模、健康状态与指标口径浏览"""

        async def _safe(label: str, coro):
            try:
                return label, {"ok": True, "data": await coro}
            except Exception as exc:
                logger.warning(f"知识库状态探测失败（{label}）：{exc}")
                return label, {"ok": False, "error": str(exc)}

        # 仓储对象无状态，按需现建；Meta 需要短会话，Qdrant / ES 用应用级客户端
        async def _meta_counts() -> dict:
            async with meta_mysql_client_manager.session_factory() as session:
                return await MetaMySQLRepository(session).count_knowledge()

        results = await asyncio.gather(
            _safe("meta_mysql", _meta_counts()),
            _safe(
                "qdrant_columns",
                ColumnQdrantRepository(qdrant_client_manager.client).count_points(),
            ),
            _safe(
                "qdrant_metrics",
                MetricQdrantRepository(qdrant_client_manager.client).count_points(),
            ),
            _safe(
                "es_values",
                ValueESRepository(es_client_manager.client).count_documents(),
            ),
        )

        meta_result = results[0][1]
        meta_data = meta_result.get("data") or {}
        status = {
            "meta_mysql": {
                "ok": meta_result["ok"],
                "tables": meta_data.get("tables", 0),
                "columns": meta_data.get("columns", 0),
                "metrics": meta_data.get("metrics", 0),
                "error": meta_result.get("error"),
            },
            "qdrant": {
                "ok": results[1][1]["ok"] and results[2][1]["ok"],
                "column_points": (
                    results[1][1]["data"] if results[1][1]["ok"] else None
                ),
                "metric_points": (
                    results[2][1]["data"] if results[2][1]["ok"] else None
                ),
            },
            "elasticsearch": {
                "ok": results[3][1]["ok"],
                "value_documents": (
                    results[3][1]["data"] if results[3][1]["ok"] else None
                ),
            },
            "metric_catalog": list_metric_catalog(),
            "rebuild": self._rebuild_summary(),
        }
        status["all_ok"] = all(
            (status["meta_mysql"]["ok"], status["qdrant"]["ok"], status["elasticsearch"]["ok"])
        )
        return status

    def _rebuild_summary(self) -> dict:
        """最近一次重建执行状态的可序列化摘要"""
        state = self.state
        return {
            "running": state.running,
            "last_started_at": state.last_started_at,
            "last_finished_at": state.last_finished_at,
            "last_duration_seconds": state.last_duration_seconds,
            "last_error": state.last_error,
            "last_triggered_by": state.last_triggered_by,
        }

    # ==================== 异步全量重建 ====================

    async def trigger_rebuild(self, auth: AdminAuthContext) -> dict:
        """触发一次全量重建（后台执行），互斥锁 + 冷却窗口双重保护"""

        # 在请求协程内同步抢锁：检查与抢占之间没有 await，不存在竞态窗口；
        # 抢到的锁由后台任务在结束时释放。若等到任务内部才抢锁，
        # 两个并发触发可能双双通过 locked() 检查后串行各跑一次。
        if self._rebuild_lock.locked():
            raise HTTPException(409, "知识库重建正在执行中，请等待完成后再次触发")
        # 冷却校验：上一次启动至今不足冷却窗口则拒绝（成功失败都算）
        if (
            self.state.last_started_at is not None
            and time.time() - self.state.last_started_at < REBUILD_COOLDOWN_SECONDS
        ):
            remaining = int(
                REBUILD_COOLDOWN_SECONDS - (time.time() - self.state.last_started_at)
            )
            raise HTTPException(
                409, f"距上次重建不足冷却窗口，请约 {remaining} 秒后再试"
            )

        # 抢锁必须发生在返回响应之前：锁被后台任务在 finally 中释放
        await self._rebuild_lock.acquire()

        # 占锁 + 记录启动状态，后台任务真正执行
        self.state = RebuildState(
            running=True,
            last_started_at=time.time(),
            last_triggered_by=auth.username,
        )
        # 任务引用必须强持有：asyncio 只保留运行中任务的弱引用，
        # 无人引用的任务可能被垃圾回收而静默中断
        self._rebuild_task = asyncio.get_running_loop().create_task(
            self._run_rebuild()
        )
        return {
            "message": "知识库全量重建已开始（后台执行中，问数召回期间短暂不完整）",
            "state": self._rebuild_summary(),
        }

    async def _run_rebuild(self) -> None:
        """真正的重建执行体：成功失败都更新状态，永远释放锁

        锁由 trigger_rebuild 在请求协程内提前抢占，这里只负责执行与释放。
        """
        started = time.time()
        try:
            result = await self._rebuild_runner()
            self.state.running = False
            self.state.last_finished_at = time.time()
            self.state.last_duration_seconds = round(time.time() - started, 1)
            self.state.last_error = None
            self.state.detail = result if isinstance(result, dict) else {}
            logger.info(
                f"知识库全量重建完成，耗时 {self.state.last_duration_seconds}s"
            )
        except Exception as exc:
            self.state.running = False
            self.state.last_finished_at = time.time()
            self.state.last_duration_seconds = round(time.time() - started, 1)
            self.state.last_error = str(exc)
            logger.exception("知识库全量重建失败")
        finally:
            self._rebuild_lock.release()
