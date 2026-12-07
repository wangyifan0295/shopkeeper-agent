# 任务执行规范总览

本目录存放面向 AI Agent 的 L2 任务执行契约。每类维护任务按“前置影响评估 → 最小化改动 → 明确 Check 门禁”执行。

## 任务路由

| 任务类型 | 契约文件 | 适用场景 |
| --- | --- | --- |
| 后端代码变更 | [backend-change.md](backend-change.md) | FastAPI 路由、Service、Repository、预测引擎、采集逻辑 |
| 前端代码变更 | [frontend-change.md](frontend-change.md) | 前台工作台视图/组件、管理端 `/#admin` 页面、API 类型 |
| 库表与配置变更 | [schema-and-config.md](schema-and-config.md) | MySQL `dw`/`admin` 表结构、`.env`、`.env.admin`、`app_config.yaml` |
| 发版与上线检查 | [release-check.md](release-check.md) | 分支核对、CI 同步、服务器 `deploy.sh` 上线与回滚 |

## 通用纪律
1. **先查影响面**：动代码前先读 [../map/effects/CONTEXT.md](../map/effects/CONTEXT.md)，只加载命中的对象卡和流程卡。
2. **源码为唯一真相**：若文档/卡片与源码不一致，以源码为准，并在同次任务中修正卡片。
3. **地图同步维护**：新增/删除路由、数据表、环境变量或跨模块依赖时，更新对应卡片并重跑 `python -I docs/map/_tools/index.py` 与 `python -I docs/map/_tools/links.py`。
