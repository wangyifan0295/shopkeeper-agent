---
type: process
title: 胜率预测与赛前 AI 点评
description: 实时名单回填或手动选人 → OpenSkill + Plackett-Luce 精确求解 → 可选 BigModel 赛前点评
status: verified
verified_at: 2026-12-07
commit: 5b6776d
consumes: [../objects/domain/dw-schema.md, ../objects/domain/admin-schema.md, ../objects/backend/foxminer-ingest.md]
produces: [../objects/domain/winrate-model.md, ../objects/frontend/workbench-views.md]
---

# 胜率预测与赛前 AI 点评

为前台 6 人对局阵容计算严格归一的吃鸡率（100%）与前三率（300%），并支持实时名单回填与大模型赛前点评。

## Input → Movement → Output
输入为 6 名选手与对应棋手（手动选择或 `foxminer` 实时名单一键回填）以及 `dw` 历史对局。系统先加载或懒构建内存 `WinRatePredictService` 训练快照，再通过 Plackett-Luce 全排列精确求解概率，必要时调用 BigModel 生成点评。输出为 6 人概率分布、特征归因与文本点评，渲染于 `PredictView.tsx`。

## Why this shape
预测快照常驻进程内存且仅在管理端写库后失效，保证前台并发预测毫秒级响应；实时名单回填跨库查 `admin.player_alias_map`，避免主播改名导致无法匹配历史战绩。

## Steps
1. 可选回填：前端请求 `GET /api/predict/foxminer-live`（`app/api/routers/predict_router.py:120`），`fetch_live_snapshot`（`app/services/foxminer_live_service.py:140`）拉取实时名单并按 `admin.player_alias_map` 对齐标准名。
2. 发起预测：前端提交 6 座位至 `POST /api/predict/match`（`app/api/routers/predict_router.py:79`）。
3. 模型计算：`WinRatePredictService`（`app/services/winrate_predict_service.py:906`）从只读池加载历史对局（有缓存则复用），调用 `_stage_plackett_luce_exact_probs`（`:145`）精确求解 720 种排列。
4. 可选点评：前端请求 `POST /api/predict/explain`（`app/api/routers/predict_router.py:97`），通过 `app/core/llm.py` 调用智谱 BigModel 返回赛前点评。

## If you change this
- **Hits:** [胜率预测引擎](../objects/domain/winrate-model.md)、[API 路由与依赖注入](../objects/backend/api-routers.md)（`predict_router`）、[前台工作台](../objects/frontend/workbench-views.md)（`PredictView.tsx`）
- **Does not hit:** 管理端登录认证、`dw_stats_repository`

## Surfaces
| Surface | Role |
| --- | --- |
| 前台 `PredictView.tsx` | 选人、实时回填与结果展示 |
| BigModel API | 唯一 LLM 外部消费点 |

## See
- Objects: [胜率预测引擎](../objects/domain/winrate-model.md)、[Foxminer 采集与实时名单](../objects/backend/foxminer-ingest.md)
- Source: [app/api/routers/predict_router.py](../../../app/api/routers/predict_router.py)
