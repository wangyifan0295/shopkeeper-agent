---
type: object
title: MySQL 三连接池与配置
description: 物理隔离的 3 套异步连接池及 .env / .env.admin 双配置文件加载
cluster: backend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: app/clients/mysql_client_manager.py
---

# MySQL 三连接池与配置（`MySQLClientManager`）

管理 `dw` 只读池、`admin_dw` 读写池、`admin` 审计池三套 SQLAlchemy 异步连接池，并从 `conf/app_config.yaml` 与 `.env` / `.env.admin` 加载凭据。

## Why this shape
数据库口令单一真相源位于 `.env`（经 OmegaConf `${oc.env:...}` 注入）；管理端网页登录配置因 Argon2 哈希含 `$` 符号，独立存放于 `.env.admin` 且不注入 Docker，规避 Compose 环境变量插值破坏哈希。

## Shape
- `MySQLClientManager`：封装异步引擎与 `async_sessionmaker` 初始化/释放 — `app/clients/mysql_client_manager.py:22`
- `conf/app_config.yaml`：声明 `db_dw`、`db_admin`、`db_admin_dw` 与 `llm` 配置 — `conf/app_config.yaml:15`, `:23`, `:30`, `:37`
- `app/conf/app_config.py`：OmegaConf dataclass 装配 — `app/conf/app_config.py:64`
- `app/conf/admin_security_config.py`：加载 `.env.admin` 与 Argon2 校验 — `app/conf/admin_security_config.py:68`

Citations: `app/clients/mysql_client_manager.py:22`, `conf/app_config.yaml:15`, `app/conf/admin_security_config.py:68`

## Connected to
- **owns:** `dw_mysql_client_manager`, `admin_dw_mysql_client_manager`, `admin_mysql_client_manager`
- **owned-by:** [API 路由与依赖注入](api-routers.md)（由 `lifespan.py` 启停）
- **joins:** [DW 数仓表结构](../domain/dw-schema.md)、[Admin 管理库表结构](../domain/admin-schema.md)
- **looks-like-but-is-not:** Docker 容器环境变量（`.env.admin` 仅后端 Python 进程读取）

## If you change this
- **Hits:** `app/api/lifespan.py`、`docker/mysql/z_admin_security.sh`、`app/scripts/init_security_and_admin.py`、`.env.example` / `.env.admin.example`
- **Does not hit:** 前端静态构建产物（`frontend/dist`）

## Surfaces
| Surface | Role |
| --- | --- |
| FastAPI `lifespan` | 应用启动建池、关闭释放 |
| `app/scripts/*` | 导入与迁移脚本直接复用连接池 |

## See
- Source: [app/clients/mysql_client_manager.py](../../../../app/clients/mysql_client_manager.py)
- Config: [conf/app_config.yaml](../../../../conf/app_config.yaml)
