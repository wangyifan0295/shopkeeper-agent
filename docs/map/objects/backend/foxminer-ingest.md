---
type: object
title: Foxminer 采集与实时名单
description: 外部数据源白名单客户端、实时名单名称对齐与三层消歧审核入库
cluster: backend
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: app/services/admin_ingest_service.py
---

# Foxminer 采集与实时名单（`FoxminerClient` + `AdminIngestService` + `foxminer_live_service`）

对接外部数据源 `foxminer.icu`，一边支撑前台胜率预测页“实时名单一键回填”，一边支撑管理端采集审核台的增量拉取、三层消歧与单事务批量入库。

## Why this shape
外部接口选手昵称存在别名与脏数据，且不可信；因此用 `FoxminerClient` 强制白名单/频控/体积上限，采集数据先落 `admin.ingest_staging_match` 经人工审核消歧再进 `dw` 正式库，同时让实时名单链路复查 `player_alias_map` 保持名称一致。

## Shape
- `FoxminerClient`：白名单域名校验、请求频控与响应体积限制 — `app/services/foxminer_client.py:36`
- `normalize_live_payload` / `fetch_live_snapshot`：实时名单清洗并读取 `admin.player_alias_map` 映射 — `app/services/foxminer_live_service.py:25`, `:140`
- `AdminIngestService`：增量拉取暂存、三层消歧（identity → 映射 → 人工指认）、批量入库与忽略废局 — `app/services/admin_ingest_service.py:74`

Citations: `app/services/foxminer_client.py:36`, `app/services/foxminer_live_service.py:140`, `app/services/admin_ingest_service.py:74`

## Connected to
- **owns:** 外部数据采集、暂存审核流转与实时名单归一化
- **owned-by:** [API 路由与依赖注入](api-routers.md)（`predict_router` + `admin_router`）
- **joins:** [Admin 管理库表结构](../domain/admin-schema.md)、[管理端核心写服务与认证](admin-services.md)、[胜率预测引擎](../domain/winrate-model.md)（入库后失效缓存）
- **looks-like-but-is-not:** `app/scripts/fetch_foxminer_matches.py`（早期离线抓数脚本，现行在线采集走 `AdminIngestService`）

## If you change this
- **Hits:** [前台工作台](../frontend/workbench-views.md)（`PredictView.tsx` 实时回填）、[前端管理端 SPA](../frontend/admin-spa.md)（`IngestAdminPage.tsx`）、[胜率预测引擎](../domain/winrate-model.md)
- **Does not hit:** 前台数据大盘、棋手榜、对局记录只读查询

## Surfaces
| Surface | Role |
| --- | --- |
| `predict_router` | `GET /api/predict/foxminer-live` |
| `admin_router` | `/api/admin/ingest/*` 采集与审核操作 |

## See
- Source: [app/services/admin_ingest_service.py](../../../../app/services/admin_ingest_service.py)
- Live: [app/services/foxminer_live_service.py](../../../../app/services/foxminer_live_service.py)
- Client: [app/services/foxminer_client.py](../../../../app/services/foxminer_client.py)
