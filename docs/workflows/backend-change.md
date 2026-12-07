# 后端代码变更契约

单一职责：安全完成 `app/` 与 `main.py` 的功能开发、缺陷修复或性能优化，不破坏只读隔离与缓存一致性。

## Inputs
- Reference (every run): `../../AGENTS.md`
- Reference (every run): `../map/effects/CONTEXT.md`
- Working (this run): 变更影响索引命中的 `../map/objects/` 与 `../map/processes/` 卡片及目标 `.py` 源码

禁止加载：未命中的全部对象卡、`frontend/` 非关联文件。

## Process
1. 查 [../map/effects/CONTEXT.md](../map/effects/CONTEXT.md) 确认本次修改的 Hits / Does not hit。
2. 核对连接池边界：前台只读接口仅通过 `app/api/dependencies.py` 注入 `dw_readonly`；管理端写操作仅通过 `app/api/admin_dependencies.py` 注入 `admin_dw` / `admin` 读写池。
3. 若改动涉及对局或维表写入（`dw` 库写操作）：
   - 确保写入操作记录到 `admin.admin_audit_log`（before/after 快照）。
   - 确保调用 `winrate_predict_service` 缓存失效方法，避免预测结果陈旧。
4. 若改动影响接口入参/出参结构，同步检查 `frontend/src/lib/` 或 `frontend/src/admin/adminApi.ts` 与对应 `types/`。
5. 若新增/删除路由或跨模块依赖，同步更新 `docs/map/` 对应卡片。

## Outputs
- 变更后的 `app/` 或 `main.py` 源码（必要时含同步更新的前端类型与 `docs/map/` 卡片）。

## Check
从仓库根目录依次运行：
1. `uv run ruff check app main.py`（必须 0 错误）。
2. 如改动涉及采集/管理端/实时名单，运行对应验证脚本（如 `uv run python -m app.scripts.test_foxminer_live` 或针对性测试）。
3. 如更新了 `docs/map/`，运行 `python -I docs/map/_tools/links.py`（必须 0 broken）。
