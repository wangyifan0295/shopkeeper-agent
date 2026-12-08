---
type: object
title: 前端管理端 SPA
description: 通过 /admin 懒加载隔离的 Ant Design 管理后台（5 个页面）
cluster: frontend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: frontend/src/admin/AdminApp.tsx
---

# 前端管理端 SPA（`frontend/src/admin/`）

通过 `/admin` 入口按需懒加载的独立管理子应用，提供单管理员登录、维表管理、采集审核台、对局维护与审计日志回滚界面。

## Why this shape
管理端表格与表单交互复杂，选用 Ant Design 提升开发效率；放在独立 `admin/` 目录并经 `main.tsx` 懒加载，使前台访客完全不承担 AntD 的包体积。

## Shape
- `frontend/src/admin/AdminApp.tsx`：管理端壳层、登录态检查与 5 页面导航
- `frontend/src/admin/adminApi.ts`：统一封装 `/api/admin/*` 请求、HttpOnly Cookie 凭据与 CSRF Header
- `frontend/src/admin/pages/`：`LoginPage`、`DimensionsAdminPage`（1066L）、`IngestAdminPage`（599L）、`MatchesAdminPage`（847L）、`AuditLogsPage`（440L）
- `frontend/src/admin/types.ts`：管理端前后端接口类型契约

Citations: `frontend/src/admin/AdminApp.tsx:1`, `frontend/src/admin/adminApi.ts:1`

## Connected to
- **owns:** 管理端 UI 状态、CSRF 请求头注入与表单校验
- **owned-by:** `frontend/src/main.tsx`（`/admin` 懒加载分支）
- **joins:** [API 路由与依赖注入](../backend/api-routers.md)（`/api/admin/*`）、[管理端核心写服务与认证](../backend/admin-services.md)
- **looks-like-but-is-not:** [前台工作台](workbench-views.md)（独立样式 `admin.css` 与独立 API 封装）

## If you change this
- **Hits:** `frontend/dist` 静态产物；若改动表单字段需同步核对 `app/api/routers/admin_router.py`
- **Does not hit:** 前台工作台主包体积与只读路由

## Surfaces
| Surface | Role |
| --- | --- |
| 浏览器 `http://<host>:8080/admin` | 单管理员后台操作入口 |

## See
- Source: [frontend/src/admin/AdminApp.tsx](../../../../frontend/src/admin/AdminApp.tsx)
- API: [frontend/src/admin/adminApi.ts](../../../../frontend/src/admin/adminApi.ts)
