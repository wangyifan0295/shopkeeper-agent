# 万象棋数据工作台（服务器版） — AGENTS.md

当前仓库目录名为 `shopkeeper-agent`，实际运行业务为**万象棋数据工作台服务器版**（分支 `feature/wanxiang-chess-server`）。
技术栈：FastAPI（Python 3.14 / uv）+ React 19（Vite / pnpm）+ MySQL 8.0 单容器。

## 名称消歧
- 仓库名 `shopkeeper-agent` = 万象棋数据工作台（历史仓库名，当前分支已移除电商问数 / Qdrant / ES / Meta）。
- 前台工作台 = `frontend/src/views/`（5 主视图 + 2 详情页）；管理端 = `frontend/src/admin/`（`/#admin` 懒加载）。

## 路由表（按需加载，禁止全仓扫描）

| 你要做什么 | 第一跳入口 |
| --- | --- |
| 了解模块职责、数据表与调用链路 | [docs/map/AGENTS.md](docs/map/AGENTS.md) |
| 修改代码前评估“改这里会影响谁” | [docs/map/effects/CONTEXT.md](docs/map/effects/CONTEXT.md) |
| 开发 / 修复后端接口、预测引擎、采集或管理端 | [docs/workflows/backend-change.md](docs/workflows/backend-change.md) |
| 开发 / 修复前台工作台或 `/#admin` 页面 | [docs/workflows/frontend-change.md](docs/workflows/frontend-change.md) |
| 变更数据库表结构、环境变量或账号配置 | [docs/workflows/schema-and-config.md](docs/workflows/schema-and-config.md) |
| 本地启动、首次部署、CI 与服务器上线 | [README.md](README.md) 与 [docs/workflows/release-check.md](docs/workflows/release-check.md) |

## 核心红线（不可违背）
1. **连接池隔离**：前台只读链路只能用 `dw_readonly` 池；写操作必须走 `admin_dw` / `admin` 读写池。
2. **预测缓存联动**：管理端任何对局或维表写入，必须触发 `winrate_predict_service` 缓存失效并记录审计日志。
3. **凭据边界**：`.env.admin` 严禁注入 Docker Compose；代码与配置中严禁硬编码口令。
4. **分支定位**：本分支仅服务 4G 服务器精简部署，不引入 Qdrant / ES / LangGraph 问数依赖。
5. **变更必验**：改后端必跑 `uv run ruff check app main.py`；改前端必跑 `pnpm -C frontend build`；改地图或规范必跑 `python -I docs/map/_tools/links.py` 与 `python -I docs/map/_tools/links.py docs/workflows`。

## 上下文纪律
- 单次任务只读取：本文件 + 对应任务契约 + `effects/CONTEXT.md` 命中的卡片 + 目标源码（控制在 ~8,000 tokens 内）。
