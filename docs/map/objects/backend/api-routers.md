---
type: object
title: API 路由与依赖注入
description: FastAPI 入口、生命周期、slowapi 限流与 4 组业务路由装配
cluster: backend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: main.py
---

# API 路由与依赖注入（`main.py` + `app/api/`）

统一承接 `/api/*` HTTP 请求，负责连接池生命周期管理、管理端鉴权守卫（`require_admin`）与请求级 `request_id` 注入。

## Why this shape
将前台依赖（`dependencies.py`）与管理端依赖（`admin_dependencies.py`）物理分文件拆开，确保前台路由在代码层面无法误拿到读写连接池；同时在 `lifespan.py` 启动时执行 Fail-Closed 自检。

## Shape
- `main.py`：注册 `lifespan`、`slowapi` 429 处理器、`stats_router` / `predict_router` / `admin_auth_router` / `admin_router` 与 `add_request_id` 中间件 — `main.py:23`, `:30`, `:39-46`, `:50`
- `app/api/lifespan.py`：启停 3 个 MySQL 连接池与 `.env.admin` Fail-Closed 检查 — `app/api/lifespan.py:23`
- `app/api/dependencies.py`：仅暴露 `dw_readonly` 会话与 `stats`/`predict` 仓储 — `app/api/dependencies.py:19`, `:27`, `:35`
- `app/api/admin_dependencies.py`：提供 `require_admin` 守卫（JWT Cookie + CSRF）与管理端服务装配 — `app/api/admin_dependencies.py:78`, `:112`, `:133`

Citations: `main.py:23`, `app/api/lifespan.py:23`, `app/api/admin_dependencies.py:78`

## Connected to
- **owns:** 全部 HTTP 路由契约、请求校验（Pydantic）、限流与鉴权守卫
- **owned-by:** 后端 Uvicorn 单进程（`127.0.0.1:8000`）
- **joins:** [MySQL 三连接池](mysql-pools.md)、[胜率预测引擎](../domain/winrate-model.md)、[管理端核心写服务](admin-services.md)
- **looks-like-but-is-not:** nginx 反代配置（生产环境 `/api/*` 由宿主 nginx 转发，不在此处配 CORS）

## If you change this
- **Hits:** [前台工作台](../frontend/workbench-views.md)（`statsApi.ts` / `predictApi.ts`）、[前端管理端 SPA](../frontend/admin-spa.md)（`adminApi.ts`）
- **Does not hit:** 数据库物理表结构（除非同步改 SQL）

## Surfaces
| Surface | Role |
| --- | --- |
| 宿主 nginx `:80` | 反向代理 `/api/*` 到 `127.0.0.1:8000` |
| `deploy.sh` | 通过 `GET /docs` 执行上线健康检查 |

## See
- Source: [main.py](../../../../main.py)
- Lifespan: [app/api/lifespan.py](../../../../app/api/lifespan.py)
- Admin Router: [app/api/routers/admin_router.py](../../../../app/api/routers/admin_router.py)
