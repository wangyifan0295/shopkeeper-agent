---
type: object
title: DW 数仓表结构
description: 万象棋核心维表（赛季/阵营/棋手）与对局事实表（5 张表）
cluster: domain
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: docker/mysql/dw.sql
---

# DW 数仓表结构（`dw` 库）

承载前台数据大盘、胜率预测与管理端维护的全部业务事实与维表数据。

## Why this shape
采用星型模型分离维表与对局事实表，使前台聚合查询与 OpenSkill 滚动状态重放共享同一套稳定口径，同时允许数据库层对 `dw_readonly` 仅授予这 5 张表的 `SELECT` 权限。

## Shape
- `dim_season`（赛季时间窗口）— `docker/mysql/dw.sql:9`
- `dim_faction`（阵营维表，含禁用标记）— `docker/mysql/dw.sql:26`
- `dim_lord`（23 位棋手目录）— `docker/mysql/dw.sql:43`
- `fact_match`（对局主表）— `docker/mysql/dw.sql:77`
- `fact_match_player`（单局 6 人座位与排名明细）— `docker/mysql/dw.sql:90`

Citations: `docker/mysql/dw.sql:9`, `docker/mysql/dw.sql:77`, `docker/mysql/dw.sql:90`

## Connected to
- **owns:** `dim_season`, `dim_faction`, `dim_lord`, `fact_match`, `fact_match_player`
- **owned-by:** [MySQL 三连接池](../backend/mysql-pools.md)
- **joins:** [Admin 管理库表结构](admin-schema.md)（通过选手名称/映射与对局 ID 关联）
- **looks-like-but-is-not:** 完整版中的 `meta` 元数据库（本分支已移除，属 `ghost`）

## If you change this
- **Hits:** [API 路由与依赖](../backend/api-routers.md)、[管理端核心写服务](../backend/admin-services.md)、[胜率预测引擎](winrate-model.md)、`docker/mysql/z_admin_security.sh`（若新增表需补 `GRANT SELECT`）
- **Does not hit:** `admin` 审计表结构、[前端管理端 SPA](../frontend/admin-spa.md) 登录鉴权逻辑

## Surfaces
| Surface | Role |
| --- | --- |
| 前台 `dw_stats_repository` / `dw_predict_repository` | 只读（`dw_readonly` 账号） |
| 管理端 `dw_admin_repository` | 读写（`admin_rw` 账号） |

## See
- Source: [docker/mysql/dw.sql](../../../../docker/mysql/dw.sql)
- Repo: [app/repositories/mysql/dw/dw_stats_repository.py](../../../../app/repositories/mysql/dw/dw_stats_repository.py)
