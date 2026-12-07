---
type: process
title: 管理端鉴权、写库审计与一键回滚
description: 单管理员 Argon2id 登录 → JWT+CSRF 守卫 → 写库落盘审计快照 → 误操作回滚
status: verified
verified_at: 2026-12-07
commit: 5b6776d
consumes: [../objects/backend/mysql-pools.md, ../objects/domain/admin-schema.md]
produces: [../objects/domain/dw-schema.md, ../objects/backend/admin-services.md]
---

# 管理端鉴权、写库审计与一键回滚

保障 `/api/admin/*` 所有变更受单管理员强认证保护，且每次核心写操作均留痕可回滚。

## Input → Movement → Output
输入为 `.env.admin` 凭据配置与管理员在 `/#admin` 提交的登录或业务变更请求。请求依次经过限流、Argon2id/JWT/CSRF 校验、`AdminDWService` 事务写库与审计快照落盘。输出为更新后的 `dw`/`admin` 数据、`admin.admin_audit_log` 记录以及失效后的预测缓存。

## Why this shape
采用 Fail-Closed 自检：`.env.admin` 缺失或非法时，所有 `/api/admin/*` 直接拒绝服务而非降级放行；内存限流器配合 systemd 单进程运行，零外部 Redis 依赖，适配 4G 服务器。

## Steps
1. 启动自检：`lifespan.py` 启动时调用 `load_admin_security_config()`（`app/api/lifespan.py:34`），缺失则告警并触发全接口拒绝服务。
2. 登录签发：`POST /api/admin/auth/login`（`app/api/routers/admin_router.py:181`）经 slowapi 限流与 `AdminAuthService`（`app/services/admin_auth_service.py:55`）校验 Argon2id，签发 HttpOnly JWT Cookie 与 CSRF Token。
3. 业务守卫：所有写接口依赖 `require_admin`（`app/api/admin_dependencies.py:78`）双重校验 Cookie + CSRF Header。
4. 写库与回滚：`AdminDWService`（`app/services/admin_dw_service.py:60`）写入 before/after 快照至 `admin.admin_audit_log`，支持 `AuditLogsPage.tsx` 一键还原 match / merge 误操作，并同步刷新预测缓存。

## If you change this
- **Hits:** [管理端核心写服务与认证](../objects/backend/admin-services.md)、[API 路由与依赖注入](../objects/backend/api-routers.md)、[前端管理端 SPA](../objects/frontend/admin-spa.md)（`adminApi.ts`）
- **Does not hit:** 前台只读路由（`stats_router` / `predict_router`）

## Surfaces
| Surface | Role |
| --- | --- |
| 管理端 `/#admin` | 登录与全部写操作入口 |
| 宿主机 `.env.admin` | 凭据唯一来源（不进容器） |

## See
- Objects: [管理端核心写服务与认证](../objects/backend/admin-services.md)、[Admin 管理库表结构](../objects/domain/admin-schema.md)
- Source: [app/api/admin_dependencies.py](../../../app/api/admin_dependencies.py)
