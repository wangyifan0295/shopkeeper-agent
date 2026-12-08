---
type: object
title: 前台工作台
description: React 19 + Tailwind + ECharts 构建的 5 主视图与 2 详情页只读工作台
cluster: frontend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: frontend/src/App.tsx
---

# 前台工作台（`frontend/src/views/` + `components/` + `lib/`）

面向普通用户的只读数据工作台，提供数据大盘、胜率预测、选手榜（含详情）、棋手榜（含详情）与对局记录 5 大视图。

## Why this shape
前台完全不依赖 Ant Design，仅用轻量 Tailwind + ECharts 保持首屏体积小；通过标准路径路由将 `/admin` 管理端懒加载隔离，避免前台加载重量级后台组件库。

## Shape
- `frontend/src/App.tsx`：顶层壳层、全局赛季/主题状态与视图切换
- `frontend/src/views/`：5 主视图（`DashboardView`, `PredictView` [1412L], `PlayersView`, `LordsView`, `MatchesView`）+ 2 详情页（`PlayerDetailView`, `LordDetailView`）
- `frontend/src/lib/`：`statsApi.ts`、`predictApi.ts`、`echarts.ts`、`liveSchedule.ts`、`format.ts`
- `frontend/src/components/`：13 个可复用组件（图表容器、棋手选择器、赛程倒计时等）

Citations: `frontend/src/App.tsx:1`, `frontend/src/lib/statsApi.ts:1`, `frontend/src/lib/predictApi.ts:1`

## Connected to
- **owns:** 前台展示状态、图表配置、赛程倒计时与预测表单交互
- **owned-by:** `frontend/src/main.tsx`
- **joins:** [API 路由与依赖注入](../backend/api-routers.md)（消费 `/api/stats/*` 与 `/api/predict/*`）
- **looks-like-but-is-not:** [前端管理端 SPA](admin-spa.md)（前台禁止导入 `admin/` 或 `antd`）

## If you change this
- **Hits:** `frontend/dist` 构建产物（push 后由 CI 自动同步到服务器，nginx 直接生效）
- **Does not hit:** 前端静态构建产物以外的后端代码、[前端管理端 SPA](admin-spa.md)（除非改动 `main.tsx` 路径分发）

## Surfaces
| Surface | Role |
| --- | --- |
| 浏览器 `http://<host>:8080/` | 普通用户直接访问 |
| GitHub Actions `deploy.yml` | 执行 `pnpm -C frontend build` 生成静态产物 |

## See
- Source: [frontend/src/App.tsx](../../../../frontend/src/App.tsx)
- Predict View: [frontend/src/views/PredictView.tsx](../../../../frontend/src/views/PredictView.tsx)
