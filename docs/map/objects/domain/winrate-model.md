---
type: object
title: 胜率预测引擎
description: OpenSkill 滚动校准 + Plackett-Luce 全排列精确求解 + BigModel 赛前点评
cluster: domain
universe: live
status: verified
verified_at: 2026-12-07
commit: 5b6776d
entity: app/services/winrate_predict_service.py
---

# 胜率预测引擎（`WinRatePredictService`）

基于历史对局训练内存快照，计算 6 人对局的严格归一吃鸡率（和为 100%）与前三率（和为 300%），并提供可选 LLM 赛前点评。

## Why this shape
6 人对局全排列仅 $6! = 720$ 种，用 `numpy` 精确求解 Plackett-Luce 概率比蒙特卡洛更快且零随机抖动；模型快照缓存在单进程内存中，避免每次请求重放全量历史对局。

## Shape
- `_stage_plackett_luce_exact_probs`（Plackett-Luce 精确求解）— `app/services/winrate_predict_service.py:145`
- `_RollingState`（选手/棋手慢快特征/搭档统计滚动状态）— `app/services/winrate_predict_service.py:225`
- `_fit_constrained_pl` / `_evaluate_dual_head`（受限 PL 拟合与双头评估）— `app/services/winrate_predict_service.py:711`, `:800`
- `_TrainedModelSnapshot` / `WinRatePredictService`（缓存快照与对外预测/点评接口）— `app/services/winrate_predict_service.py:891`, `:906`

Citations: `app/services/winrate_predict_service.py:145`, `app/services/winrate_predict_service.py:906`

## Connected to
- **owns:** 进程内训练快照缓存、概率预测与 AI 点评编排
- **owned-by:** [API 路由与依赖](../backend/api-routers.md)（`predict_router`）
- **joins:** [DW 数仓表结构](dw-schema.md)（读取历史对局）、`app/core/llm.py`（BigModel 点评）
- **looks-like-but-is-not:** 完整版中的 LangGraph 智能问数 Agent（本服务仅单次 LLM 点评调用，无多节点图编排）

## If you change this
- **Hits:** [API 路由与依赖](../backend/api-routers.md)（`predict_router`）、[管理端核心写服务](../backend/admin-services.md)（缓存失效调用点）、[前台工作台](../frontend/workbench-views.md)（`PredictView.tsx`）
- **Does not hit:** 前台数据大盘（`stats_router`）、管理端认证

## Surfaces
| Surface | Role |
| --- | --- |
| `predict_router` | 读取下拉选项、执行预测与赛前点评 |
| `admin_dw_service` / `admin_ingest_service` | 写库后触发缓存失效 |

## See
- Source: [app/services/winrate_predict_service.py](../../../../app/services/winrate_predict_service.py)
- LLM: [app/core/llm.py](../../../../app/core/llm.py)
