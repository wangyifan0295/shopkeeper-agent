# 前端代码变更契约

单一职责：安全完成 `frontend/src/` 前台工作台或 `/#admin` 管理端的开发与修复，保持前后台依赖隔离。

## Inputs
- Reference (every run): `../../AGENTS.md`
- Reference (every run): `../map/effects/CONTEXT.md`
- Working (this run): [../map/objects/frontend/workbench-views.md](../map/objects/frontend/workbench-views.md) 或 [../map/objects/frontend/admin-spa.md](../map/objects/frontend/admin-spa.md) 及目标 `.ts` / `.tsx` 源码

禁止加载：未涉及的后端实现细节。

## Process
1. 确认改动归属：前台工作台（`views/` + `components/` + `lib/`）与管理端（`admin/`）严格隔离。
2. **包体积红线**：前台工作台禁止引入 `antd` 或 `@ant-design/icons`，保持 `/#admin` 通过 `React.lazy` 按需懒加载。
3. 核对接口类型：`statsApi.ts` / `predictApi.ts` / `adminApi.ts` 及 `types/` 必须与后端对应 Router 的响应字段一致。
4. 若修改管理端写操作，确保沿用 `adminApi.ts` 统一的 Cookie + CSRF Header 封装，不绕过鉴权机制。

## Outputs
- 变更后的 `frontend/src/` 源码（必要时含 `docs/map/` 前端卡片更新）。

## Check
从仓库根目录依次运行：
1. `pnpm -C frontend lint`（`tsc --noEmit` 必须通过）。
2. `pnpm -C frontend build`（生产构建必须无报错）。
3. 如更新了 `docs/map/`，运行 `python -I docs/map/_tools/links.py`（必须 0 broken）。
