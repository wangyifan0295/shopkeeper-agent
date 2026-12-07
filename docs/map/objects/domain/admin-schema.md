---
type: object
title: Admin 管理库表结构
description: 管理端审计日志、选手曾用名映射与采集暂存表（3 张表）
cluster: domain
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: docker/mysql/z_admin_security.sh
---

# Admin 管理库表结构（`admin` 库）

独立于 `dw` 数仓的管理端专属库，保存审计快照、选手曾用名映射与 foxminer 采集暂存队列。

## Why this shape
将审计与采集草稿物理隔离到独立 `admin` 库，使前台只读账号 `dw_readonly` 彻底不可见管理数据，同时保证每次写库前后快照可独立追溯与一键回滚。

## Shape
- `admin.admin_audit_log`（操作审计与 before/after 快照）— `docker/mysql/z_admin_security.sh:49`
- `admin.player_alias_map`（选手曾用名 → 标准名映射）— `docker/mysql/z_admin_security.sh:66`
- `admin.ingest_staging_match`（foxminer 增量拉取的待审核对局）— `docker/mysql/z_admin_security.sh:74`

Citations: `docker/mysql/z_admin_security.sh:49`, `docker/mysql/z_admin_security.sh:66`, `docker/mysql/z_admin_security.sh:74`

## Connected to
- **owns:** `admin_audit_log`, `player_alias_map`, `ingest_staging_match`
- **owned-by:** [MySQL 三连接池](../backend/mysql-pools.md)
- **joins:** [DW 数仓表结构](dw-schema.md)（审核入库后写入 `fact_match` / `fact_match_player`）
- **looks-like-but-is-not:** `dw` 维表（`player_alias_map` 仅在管理端维护，但会被实时名单链路读取）

## If you change this
- **Hits:** [管理端核心写服务](../backend/admin-services.md)、[Foxminer 采集与实时名单](../backend/foxminer-ingest.md)、`app/scripts/init_security_and_admin.py`
- **Does not hit:** 前台统计大盘（`dw_stats_repository`）、胜率预测数学求解器

## Surfaces
| Surface | Role |
| --- | --- |
| 管理端 `admin_{alias,audit,ingest}_repository` | 读写（`admin_rw` 账号） |
| `foxminer_live_service` | 只读 `player_alias_map`（做实时名单名称对齐） |

## See
- Source: [docker/mysql/z_admin_security.sh](../../../../docker/mysql/z_admin_security.sh)
- Script: [app/scripts/init_security_and_admin.py](../../../../app/scripts/init_security_and_admin.py)
