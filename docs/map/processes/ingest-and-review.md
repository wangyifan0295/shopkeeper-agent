---
type: process
title: 采集与三层消歧审核入库
description: 从 foxminer 增量拉取对局，经三层选手消歧后单事务批量写入 DW 并刷新预测缓存
status: verified
verified_at: 2026-12-07
commit: 5b6776d
consumes: [../objects/backend/foxminer-ingest.md, ../objects/domain/admin-schema.md]
produces: [../objects/domain/dw-schema.md, ../objects/domain/winrate-model.md]
---

# 采集与三层消歧审核入库

将外部数据源 `foxminer.icu` 的增量对局安全导入正式数仓 `dw`，同时保持选手标准名一致与预测缓存同步。

## Input → Movement → Output
输入为 `foxminer.icu` 历史对局接口返回与管理端 `admin.player_alias_map`。经白名单拉取落入暂存表、三层选手名称消歧（identity → 映射表 → 人工指认）并由管理员审核提交。最终在单事务内批量写入 `dw.fact_match` / `dw.fact_match_player`、记录审计快照并失效预测模型缓存。

## Why this shape
外部对局昵称经常变更且存在废局，若直接写 `dw` 会污染统计口径与胜率模型；先落 `admin.ingest_staging_match` 人工把关，可安全支持改名指认、忽略废局与事后回滚。

## Steps
1. 管理员在 `IngestAdminPage.tsx` 触发增量拉取，`admin_router.py` 经 `require_admin` 校验后调用 `AdminIngestService`（`app/services/admin_ingest_service.py:74`）。
2. `FoxminerClient` 按白名单域名与体积上限拉取外部数据（`app/services/foxminer_client.py:36`），去重后写入 `admin.ingest_staging_match`。
3. 审核台对 6 人座位执行三层消歧（直连历史选手 → 查 `admin.player_alias_map` → 人工下拉改名/指认）。
4. 管理员确认提交，`AdminIngestService` 复用 `validate_match_refs`（`app/services/admin_dw_service.py:38`）单事务写入 `dw.fact_match` / `dw.fact_match_player`，写入 `admin.admin_audit_log`，并触发 `WinRatePredictService` 缓存失效。

## If you change this
- **Hits:** [Foxminer 采集与实时名单](../objects/backend/foxminer-ingest.md)、[管理端核心写服务与认证](../objects/backend/admin-services.md)、[前端管理端 SPA](../objects/frontend/admin-spa.md)（`IngestAdminPage.tsx`）
- **Does not hit:** 前台数据大盘只读查询逻辑

## Surfaces
| Surface | Role |
| --- | --- |
| 管理端 `/#admin` 采集审核台 | 触发拉取、人工指认与提交入库 |
| 外部 `foxminer.icu` | 上游只读数据源 |

## See
- Objects: [Foxminer 采集与实时名单](../objects/backend/foxminer-ingest.md)、[Admin 管理库表结构](../objects/domain/admin-schema.md)、[DW 数仓表结构](../objects/domain/dw-schema.md)
- Source: [app/services/admin_ingest_service.py](../../../app/services/admin_ingest_service.py)
