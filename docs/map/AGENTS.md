# 系统地图入口 — docs/map/AGENTS.md

本目录是 `shopkeeper-agent`（万象棋数据工作台服务器版）的 ICM System Map。
源码是唯一真相源；本目录只提供**按需检索的索引、职责边界与变更影响图**。

## 名称消歧
- `shopkeeper-agent`（仓库名）= 万象棋数据工作台服务器版（`feature/wanxiang-chess-server`）
- `dw` 库 = 数仓业务库（5 张维表/事实表）；`admin` 库 = 管理端独立库（审计/映射/采集暂存）
- 前台工作台 = `frontend/src/views/`；管理端 = `frontend/src/admin/`（`/#admin` 懒加载）
- 历史设计参考 = [../plans/admin-management-plan.md](../plans/admin-management-plan.md)、[../plans/admin-phase2-plan.md](../plans/admin-phase2-plan.md)（已落地，仅作设计溯源）

## 导航表

| 需求 | 目标文件 |
| --- | --- |
| 了解地图阅读协议与三态定义 | [CONTEXT.md](CONTEXT.md) |
| 改代码前查“改这里会影响谁” | [effects/CONTEXT.md](effects/CONTEXT.md) |
| 查核心对象（数据表 / 后端模块 / 前端子应用） | [objects/CONTEXT.md](objects/CONTEXT.md) |
| 查核心端到端业务流程 | [processes/CONTEXT.md](processes/CONTEXT.md) |
| 查卡片字段规范 | [_meta/schema.md](_meta/schema.md) |

## 维护命令（仓库根目录执行）
- 重建索引：`python -I docs/map/_tools/index.py docs/map/objects/domain docs/map/objects/backend docs/map/objects/frontend docs/map/processes`
- 校验链接：`python -I docs/map/_tools/links.py` 与 `python -I docs/map/_tools/links.py docs/workflows`
