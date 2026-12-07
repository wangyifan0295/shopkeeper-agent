# 变更影响索引（Change-Impact Index）

修改代码前先查本表，**只打开命中的卡片**。若本表与具体卡片冲突，以卡片与源码为准并同步修正。

## 内部变更路由（改这里 → 必读这些卡）

| 你准备修改的区域 | 必读对象卡 / 流程卡 | 高频漏改提醒 |
| --- | --- | --- |
| `dw` 库表结构 / 统计口径 | [dw-schema](../objects/domain/dw-schema.md)、[api-routers](../objects/backend/api-routers.md) | 同步更新 `docker/mysql/dw.sql`；新增表需在 `z_admin_security.sh` 补 `dw_readonly` 的 `GRANT SELECT`；CI 不迁移线上库 |
| `admin` 库表 / 选手别名映射 | [admin-schema](../objects/domain/admin-schema.md)、[foxminer-ingest](../objects/backend/foxminer-ingest.md) | `player_alias_map` 同时被管理端采集与前台 `foxminer_live_service` 消费 |
| 管理端写操作 / 对局或维表修改 | [admin-services](../objects/backend/admin-services.md)、[admin-auth-and-audit](../processes/admin-auth-and-audit.md) | 必须写 `admin_audit_log` 快照，且必须触发 `WinRatePredictService` 缓存失效 |
| Foxminer 采集 / 实时名单 | [foxminer-ingest](../objects/backend/foxminer-ingest.md)、[ingest-and-review](../processes/ingest-and-review.md) | 保持白名单域名与响应体积限制；实时名单改动会影响 `PredictView.tsx` |
| 胜率预测算法 / AI 赛前点评 | [winrate-model](../objects/domain/winrate-model.md)、[winrate-predict](../processes/winrate-predict.md) | 保证吃鸡率之和 = 100%、前三率之和 = 300%；AI 点评走 `app/core/llm.py` |
| MySQL 连接池 / 环境变量 / 凭据 | [mysql-pools](../objects/backend/mysql-pools.md)、[schema-and-config](../../workflows/schema-and-config.md) | `.env.admin` 严禁进入 `docker-compose.yaml`；账号变量名需与 `z_admin_security.sh` 同源 |
| 前台 5 视图 / 公共组件 | [workbench-views](../objects/frontend/workbench-views.md)、[frontend-change](../../workflows/frontend-change.md) | 严禁在前台引入 `antd`；push 后前端随 CI 即时生效 |
| 管理端 `/#admin` 页面 | [admin-spa](../objects/frontend/admin-spa.md)、[admin-auth-and-audit](../processes/admin-auth-and-audit.md) | 所有写请求必须沿用 `adminApi.ts` 的 Cookie + CSRF 封装 |
| CI 流水线 / 上线脚本 / 依赖 | [ci-and-deploy](../processes/ci-and-deploy.md)、[release-check](../../workflows/release-check.md) | 后端改动必须在服务器执行 `deploy.sh` 才生效；单进程限制不可改多 worker（内存限流器） |

## 外部消费者清单（反向索引：谁从仓库外指向这里）
1. **GitHub Actions**（`.github/workflows/deploy.yml`）：硬编码监听分支 `feature/wanxiang-chess-server`，执行 `pnpm -C frontend build` 并覆盖服务器 `/opt/wanxiangqi`。
2. **服务器 systemd**（`/etc/systemd/system/wanxiangqi.service`）：硬编码启动 `main:app` 监听 `127.0.0.1:8000`（单进程）。
3. **服务器 nginx**（`/etc/nginx/conf.d/wanxiangqi.conf`）：静态目录硬编码指向 `/opt/wanxiangqi/frontend/dist`，`/api/` 反代至 `127.0.0.1:8000`。
4. **人工上线脚本**（`/opt/wanxiangqi/deploy.sh`）：健康检查硬编码探测 `http://127.0.0.1:8000/docs`。
