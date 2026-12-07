---
type: object
title: 管理端核心写服务与认证
description: 认证鉴权、维表维护、对局修改、选手合并与审计一键回滚
cluster: backend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: app/services/admin_dw_service.py
---

# 管理端核心写服务与认证（`AdminDWService` + `AdminAuthService`）

承接管理端全部认证会话与 `dw` / `admin` 写操作，统一保证事务一致性、审计快照落盘、回滚能力与预测缓存联动失效。

## Why this shape
将所有写路径收口到 `AdminDWService`，避免路由层直写数据库导致漏记 `admin_audit_log` 或忘记刷新 `WinRatePredictService` 内存缓存；单管理员认证配合内存限流，适配 4G 服务器单进程部署。

## Shape
- `AdminAuthService`：Argon2id 校验、JWT Cookie + CSRF Token 签发、防爆破锁定 — `app/services/admin_auth_service.py:55`
- `validate_match_refs`：对局入库前校验赛季/阵营/棋手外键合法性 — `app/services/admin_dw_service.py:38`
- `AdminDWService`：赛季/棋手/阵营 CRUD、曾用名映射与历史合并（含 Dry-Run）、对局修改、审计回滚 — `app/services/admin_dw_service.py:60`

Citations: `app/services/admin_auth_service.py:55`, `app/services/admin_dw_service.py:38`, `app/services/admin_dw_service.py:60`

## Connected to
- **owns:** 管理端全部写事务、审计快照与回滚编排
- **owned-by:** [API 路由与依赖注入](api-routers.md)（`admin_router`）
- **joins:** [DW 数仓表结构](../domain/dw-schema.md)、[Admin 管理库表结构](../domain/admin-schema.md)、[胜率预测引擎](../domain/winrate-model.md)（触发缓存失效）
- **looks-like-but-is-not:** 前台只读查询（严禁混用 `dw_readonly` 连接池）

## If you change this
- **Hits:** [Foxminer 采集与实时名单](foxminer-ingest.md)（采集入库复用 `AdminDWService`）、[胜率预测引擎](../domain/winrate-model.md)（缓存失效钩子）、[前端管理端 SPA](../frontend/admin-spa.md)
- **Does not hit:** 前台静态组件与图表渲染

## Surfaces
| Surface | Role |
| --- | --- |
| `admin_router` | 提供 `/api/admin/*` 管理接口 |
| `admin_ingest_service` | 复用校验与入库逻辑 |

## See
- Source: [app/services/admin_dw_service.py](../../../../app/services/admin_dw_service.py)
- Auth: [app/services/admin_auth_service.py](../../../../app/services/admin_auth_service.py)
