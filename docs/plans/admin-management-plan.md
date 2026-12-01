# 后台管理端实施方案

本文档为赛事数据分析与智能问数系统（`shopkeeper-agent`）首期后台管理端的定稿工程实施方案，遵循 **KISS（简洁至上）** 与 **纵深防御** 原则制定。

---

## 建设目标与边界

- **前端路线**：在现有 `frontend` 工程内基于 `#admin` Hash 路由实现 `React.lazy` 按需懒加载，引入 **Ant Design v5** 构建高交互管理界面，与前台样式及首屏包体积完全物理隔离。
- **管理员模型**：面向 **单管理员** 场景，摒弃冗余的多用户/角色 RBAC 库表，采用 `.env` 注入 **Argon2id 密码哈希** + 恒定时间校验 + 内存防爆破锁定 + `admin_audit_log` 持久化审计。
- **首期交付范围**：
  1. **安全底座加固**：数据库读写账号最小权限物理隔离、AI 问数 `sqlglot` AST 只读防火墙、敏感配置脱敏、Docker 存储端口绑定回环地址。
  2. **认证与操作审计**：单管理员登录/登出/会话自检、`HttpOnly` Cookie JWT + `X-CSRF-Token` 双重防护、全量写操作前后快照审计落库与日志查阅。
  3. **维表与对局增删改**：赛季（`dim_season`）、主公（`dim_lord`）、阵营（`dim_faction`）管理，以及 6 人同场对局（`fact_match` + `fact_match_player`）分页检索、联动新增、编辑纠错、安全删除，自动触发胜率预测缓存失效与 Elasticsearch 值域增量同步。
- **暂缓范围（留作二期）**：Foxminer 外部接口在线抓取与曾用名冲突批量对账流水线、[meta_config.yaml](../../conf/meta_config.yaml) 在线编辑与 Qdrant 全量向量重建任务。

---

## 总体安全架构

```mermaid
flowchart TB
    subgraph Browser["浏览器端 (同仓单页应用)"]
        PublicUI["前台工作台 (#chat / #dashboard / #predict 等)"]
        AdminUI["管理端懒加载包 (#admin/* + Ant Design v5)"]
    end

    subgraph FastAPI["FastAPI 后端应用"]
        PublicRouter["公开只读与问数路由 (/api/stats, /api/predict, /api/agui)"]
        SQLGuard["sqlglot AST 只读白名单防火墙"]
        AdminGuard["管理端安全依赖 (HttpOnly JWT + CSRF + slowapi 限流)"]
        AdminRouter["管理端路由 (/api/admin/*)"]
        SyncHook["一致性钩子 (清理预测缓存 + BackgroundTasks 增量同步 ES)"]
    end

    subgraph Storage["基础设施层 (仅监听 127.0.0.1)"]
        ROPool["只读连接池 (dw_readonly: 仅 dw 5 张业务表 SELECT)"]
        RWPool["管理连接池 (admin_rw: dw 读写 + admin 库读写)"]
        ES["Elasticsearch 值域索引"]
    end

    PublicUI --> PublicRouter --> SQLGuard --> ROPool
    AdminUI --> AdminGuard --> AdminRouter
    AdminRouter --> RWPool
    AdminRouter --> SyncHook
    SyncHook --> ES
```

---

## 技术栈与依赖清单

### 后端新增依赖

通过 `uv add` 引入以下完全兼容 `Python >= 3.14` 与 `SQLAlchemy 2.0 Async` 的轻量成熟库：

| 依赖包 | 用途说明 |
| :--- | :--- |
| `pwdlib[argon2]` | FastAPI 官方推荐现代密码哈希库，使用 Argon2id 算法校验管理员口令 |
| `pyjwt` | 签发与校验管理端短效会话 JWT（替代已停更的 `python-jose`） |
| `sqlglot` | 纯 Python 零依赖 SQL AST 解析器，拦截非 `SELECT` 及越权表访问 |
| `slowapi` | FastAPI 路由级速率限制器，保护管理员登录与敏感写接口 |

### 前端新增依赖

通过 `pnpm add` 在 `frontend` 目录引入（全部仅在 `#admin` 异步 Chunk 中引用）：

| 依赖包 | 用途说明 |
| :--- | :--- |
| `antd` (`^5.24.0`) | 提供 `Table`、`Modal`、`Drawer`、`Form`、`Select`、`DatePicker` 等中后台核心组件 |
| `@ant-design/icons` | 管理端导航、状态与操作按钮图标 |
| `@ant-design/v5-patch-for-react-19` | 官方 React 19 兼容补丁，确保反馈类组件在 React 19 下稳定工作 |
| `dayjs` | 配合 Ant Design `DatePicker` 处理赛季起止时间与对局日期时段 |

---

## 安全底座加固设计

### 数据库最小权限隔离

针对现有 `didilili` 账号拥有全库 `ALL PRIVILEGES` 且存量 Docker 数据卷可能已初始化的现状，采取「初始化脚本更新 + 幂等迁移脚本」双轨落地：

1. **独立管理审计库 `admin`**：新建 `admin` 数据库，物理隔离存放 `admin_audit_log` 审计表，避免与 `dw` 数仓混放。
2. **最小权限只读账号 `dw_readonly`**：
   - 仅精确授予 `dw` 库 5 张公开表的 `SELECT` 权限（`dim_season`、`dim_faction`、`dim_lord`、`fact_match`、`fact_match_player`）。
   - 前台 `DWStatsRepository`、`DWPredictRepository` 与 AI 问数 `DWMySQLRepository` 统一使用 `dw_readonly` 连接池，从 MySQL 引擎层物理杜绝任何写操作与跨库查表。
3. **管理端专用账号 `admin_rw`**：
   - 授予 `dw.*` 与 `admin.*`（以及脚本所需的 `meta.*`）读写权限。
   - 应用内单独实例化 `admin_dw_mysql_client_manager` 与 `admin_mysql_client_manager`，**仅注入给 `/api/admin/*` 路由依赖**。
4. **存量环境一键加固脚本**：提供 `app/scripts/init_security_and_admin.py`，使用 MySQL `root` 执行一次即可幂等完成库、表、双账号创建及权限收敛，无需销毁现有对局数据卷。

### 问数 SQL 只读防火墙

在 `app/repositories/mysql/dw/dw_mysql_repository.py` 中新增 `assert_safe_readonly_sql(sql: str)`，在 `validate()` 与 `run()` 执行前双重调用：
- 使用 `sqlglot.parse(sql, read="mysql")` 解析语句列表，**语句数量必须严格等于 1**（阻断 `;` 多语句注入）。
- 语法树根节点必须为查询类型（`exp.Select` / `exp.Union`），严禁 `INSERT / UPDATE / DELETE / DROP / ALTER / SHOW / SET / CALL` 及 `INTO OUTFILE` 子句。
- 提取语法树中所有 `exp.Table` 节点：禁止指定跨库 `db` 前缀（阻断访问 `mysql`、`information_schema`、`performance_schema`、`admin`、`meta`），且表名（忽略 CTE 别名后）必须属于白名单 `{dim_season, dim_faction, dim_lord, fact_match, fact_match_player}`。

### 配置脱敏与端口收敛

1. **配置脱敏**：
   - 修改 `conf/app_config.yaml` 与 `app/conf/app_config.py`，将 `db_dw`（只读）、`db_admin`（管理读写）、`db_meta` 的密码全部改为 `${oc.env:...}` 从 `.env` 读取。
   - **规避 `$` 变量展开陷阱**：由于 Argon2id 哈希形如 `$argon2id$v=19$...` 含有 `$` 字符，使用 `load_dotenv(project_root / ".env", interpolate=False)` 禁止 `python-dotenv` 误将哈希分段当作环境变量展开，并通过 `os.environ` 直接读取 `ADMIN_USERNAME`、`ADMIN_PASSWORD_HASH`、`ADMIN_JWT_SECRET`（不得经由 OmegaConf 字符串插值解析）。
2. **端口收敛**：
   - 修改 `docker/docker-compose.yaml`，将 MySQL、Elasticsearch、Kibana、Qdrant、Embedding 端口映射全部改为 `127.0.0.1:<宿主机端口>:<容器端口>`，切断外部网络直连通道。

---

## 单管理员认证与审计

### 凭证存储与防枚举校验

- **口令哈希生成工具**：提供命令行工具 `uv run python -m app.scripts.hash_admin_password`，通过 `getpass` 隐藏输入密码并输出 Argon2id 哈希串供填入 `.env`，实现代码仓与配置文件零明文口令。
- **启动自检**：若设置了管理端启用但未配置合法的 `ADMIN_PASSWORD_HASH` 或长度至少 32 字符的 `ADMIN_JWT_SECRET`，服务启动时明确打印告警并拒绝放行任何 `/api/admin/*` 请求（Fail-Closed 默认安全关闭原则）。
- **抗时序侧信道验证**：登录时无论 `username` 是否匹配 `ADMIN_USERNAME`（使用 `secrets.compare_digest` 比对），均强制执行一次 `Argon2Hasher().verify()`（用户名不匹配时校验进程启动预生成的 `DUMMY_HASH`），确保错误用户名与错误密码响应耗时一致，防止枚举管理员账号。

### 会话 Cookie 与 CSRF 防护

- **双令牌机制**：
  1. 登录成功后签发有效期默认 `120 分钟` 的 `PyJWT` 访问令牌（Payload 含 `sub`、`iat`、`exp` 及进程内存 `session_epoch`）。
  2. 通过 `Set-Cookie` 写入 `admin_session`：强制设置 `HttpOnly=True`、`SameSite="strict"`、`Path="/api/admin"`，生产环境（`ADMIN_COOKIE_SECURE=true`）附加 `Secure=True`。前端脚本无法读取会话令牌，免疫 XSS 盗取。
  3. 同时生成 32 字节加密随机 `csrf_token`，写入会话声明并通过登录/自检接口 JSON 返回给前端内存保存。
- **请求守卫依赖**：
  - 所有 `/api/admin/*`（除 `/login` 外）统一挂载 `require_admin` 依赖校验 `admin_session` Cookie。
  - 所有非安全方法（`POST`、`PUT`、`PATCH`、`DELETE`）额外强制校验请求头 `X-CSRF-Token` 与令牌内摘要 `secrets.compare_digest` 一致。
- **一键即时登出**：调用 `/api/admin/auth/logout` 时清除 Cookie 并自增进程内 `session_epoch`，使此前签发的所有未过期 JWT 立即失效。

### 防爆破限流策略

- **网关速率限制**：基于 `slowapi` 对 `POST /api/admin/auth/login` 施加单 IP `5 次/分钟` 速率限制。
- **连续失败冷却锁**：在认证服务内维护按客户端 IP 统计的滑动窗口失败记录，15 分钟内连续密码错误满 5 次则直接锁定 15 分钟（期间不消耗 Argon2 CPU 算力，防哈希 DoS 攻击），成功登录后立即清零计数。

### 操作审计表与快照结构

在 `admin` 库创建单张高内聚审计表 `admin_audit_log`：

```sql
CREATE DATABASE IF NOT EXISTS admin DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS admin.admin_audit_log (
    id             BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT '审计流水主键',
    request_id     VARCHAR(64)  NOT NULL COMMENT '关联请求追踪 ID',
    actor          VARCHAR(64)  NOT NULL COMMENT '操作管理员标识',
    action         VARCHAR(64)  NOT NULL COMMENT '动作编码，如 match.create / match.update / season.set_current',
    target_type    VARCHAR(32)  NOT NULL COMMENT '对象类型：auth / season / lord / faction / match / cache',
    target_id      VARCHAR(64)   NOT NULL DEFAULT '' COMMENT '目标业务主键，如 match_id 或 season_code',
    summary        VARCHAR(255) NOT NULL COMMENT '简明中文操作摘要',
    before_json    JSON         NULL     COMMENT '变更前完整数据快照',
    after_json     JSON         NULL     COMMENT '变更后完整数据快照',
    ip_address     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '客户端 IP',
    created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
    INDEX idx_created_at (created_at DESC),
    INDEX idx_target (target_type, target_id),
    INDEX idx_action (action)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='管理端全链路操作审计表';
```

> 所有写操作（含登录成功/失败、维表变更、对局增删改、缓存刷新）均记录审计日志；若删除或改错了对局，`before_json` 完整保留了原 `fact_match` 与 6 条 `fact_match_player` 明细，可随时核查还原。

---

## 业务功能与接口设计

### 管理端接口清单

所有接口统一挂载于 `/api/admin` 前缀下，请求体 Pydantic 模型全部开启 `model_config = ConfigDict(extra="forbid")`：

| 模块 | 方法与路径 | 功能说明 |
| :--- | :--- | :--- |
| **认证会话** | `POST /api/admin/auth/login` | 校验口令、下发 `HttpOnly` Cookie 并返回 `csrf_token` |
| | `POST /api/admin/auth/logout` | 吊销当前令牌代次并清理 Cookie |
| | `GET  /api/admin/auth/me` | 校验当前登录态并刷新获取 `csrf_token` |
| **赛季维表** | `GET  /api/admin/seasons` | 获取全部赛季列表（附带各赛季对局总数、起止时间、当前标识） |
| | `POST /api/admin/seasons` | 新增赛季（校验 `season_code` 格式与时间窗口合法性） |
| | `PUT  /api/admin/seasons/{code}` | 编辑赛季名称、起止时间、排序权重 |
| | `POST /api/admin/seasons/{code}/set-current` | 事务内原子将该赛季设为默认当前赛季（其余置 0） |
| | `DELETE /api/admin/seasons/{code}` | 删除空赛季（存在关联对局或为唯一当前赛季时拒绝删除） |
| **主公维表** | `GET  /api/admin/lords` | 获取全部主公列表（含启用状态、历史登场总次数） |
| | `POST /api/admin/lords` | 新增主公 |
| | `PATCH /api/admin/lords/{name}` | 切换主公启用/下架状态（`is_enabled`） |
| | `DELETE /api/admin/lords/{name}` | 删除主公（仅当历史登场次数为 0 时允许物理删除） |
| **阵营维表** | `GET  /api/admin/factions` | 获取全部阵营列表（含启用状态、历史被禁总场次） |
| | `POST /api/admin/factions` | 新增阵营 |
| | `PATCH /api/admin/factions/{name}` | 切换阵营启用/下架状态（`is_enabled`） |
| | `DELETE /api/admin/factions/{name}` | 删除阵营（仅当历史被禁场次为 0 时允许物理删除） |
| **对局管理** | `GET  /api/admin/matches` | 多条件分页查询对局及 6 人座位概览 |
| | `GET  /api/admin/matches/{match_id}` | 获取单场对局头信息与完整 6 人席位明细 |
| | `POST /api/admin/matches` | 新增一场 6 人对局（事务写入主从两张表） |
| | `PUT  /api/admin/matches/{match_id}` | 编辑对局信息及 6 人席位明细（不支持直接改主键，事务内覆盖明细并记快照） |
| | `DELETE /api/admin/matches/{match_id}` | 事务级联删除对局与 6 人明细（完整原数据写入审计 `before_json`） |
| **系统与审计** | `GET  /api/admin/audit-logs` | 分页按动作、对象类型、关键词筛选操作审计流水及前后对比 JSON |
| | `POST /api/admin/system/refresh-cache` | 手动强制清空胜率预测缓存并触发一次 ES 值域增量对齐 |

### 维表管理规则

- **外键完整性保护**：`dim_lord`、`dim_faction`、`dim_season` 执行删除前必须在事务内执行 `SELECT COUNT(*) ... FOR UPDATE` 检查引用数；只要大于 0，返回 `409 Conflict` 明确提示关联场次数，引导管理员改用「下架（`is_enabled=0`）」。
- **唯一当前赛季约束**：不允许将当前处于 `is_current=1` 的赛季直接取消勾选或删除，必须通过「设为当前赛季」动作平滑切到另一赛季，保证前台缺省赛季永远有效。

### 对局事务校验规则

新增与编辑对局时，Pydantic 层与数据库事务层双重执行以下不变式校验：
1. **对局标识与时段一致**：`match_id`（最长 20 字符，如 `2026-12-01T20-万象大赛`）、`match_date`、`slot_hour`（`0~23`）合法且非空；`season` 必须存在于 `dim_season`。
2. **禁用阵营校验**：`banned_faction` 为空字符串或 `None` 时存库为 `NULL`；非空时必须存在于 `dim_faction` 表中。
3. **6 人席位严格完备**：
   - `seats` 数组长度固定为 `6`；
   - `seat` 集合严格等于 `{1, 2, 3, 4, 5, 6}`；
   - `final_place`（名次）集合严格等于 `{1, 2, 3, 4, 5, 6}`（严禁并列名次或漏名次破坏胜率口径）；
   - 6 位 `player_name` 去空格后均非空且同场 6 人互不重复；
   - 6 个 `lord_name` 均存在于 `dim_lord` 表（允许同场多人选同一主公，即撞棋手）。

### 缓存与 ES 增量同步

解决修改中间场次或新增维表后的系统状态滞后问题：
1. **胜率预测缓存即时刷新**：
   - 为 `WinRatePredictService` 增加进程级原子递增计数 `_mutation_version: int = 0` 与 `invalidate_cache()` 方法，并将 `_mutation_version` 拼入 `_ensure_model` 对比签名中。
   - 每次对局增删改或赛季切换事务提交后立即调用 `winrate_predict_service.invalidate_cache()`，下次预测请求自动毫秒级重训最新全量对局，彻底修复仅靠 `(总场次, 最新 match_id)` 漏检历史场次修改的问题。
2. **ES 字段取值无感增量同步**：
   - 新增轻量服务方法 `sync_es_values_incremental(values_by_column: dict[str, set[str]])`：当新增主公、阵营、赛季或对局中写入选手昵称时，通过 FastAPI `BackgroundTasks` 直接构造 `ValueInfo(id=f"{column_id}.{val}", value=val, column_id=column_id)` 调用 `value_es_repository.index()` 幂等写入，**不执行 `drop_index`**，AI 对话问数全程零中断立即可搜到新选手与新主公。

---

## 前端 Ant Design 集成方案

### 路由按需懒加载隔离

不在 `frontend/src/App.tsx` 静态导入任何后台代码或 Ant Design 样式，而是在顶层通过轻量路由分发器隔离：

1. 新增顶层入口路由壳（改造 `main.tsx` 或抽离 `RootRouter.tsx`）：监听 `hashchange`，当 `window.location.hash.startsWith("#admin")` 时渲染 `<Suspense fallback={...}><LazyAdminApp /></Suspense>`，否则原样渲染现有 `<App />`。
2. 在 `frontend/src/admin/AdminApp.tsx` 内部才执行 `import "@ant-design/v5-patch-for-react-19"` 并包裹 Ant Design `<ConfigProvider locale={zhCN}><AntdApp>...</AntdApp></ConfigProvider>`。
3. **零侵扰保证**：普通访客打开 `#chat`、`#dashboard` 等页面时，网络面板完全不加载 `antd` 相关 JS/CSS，且前台左侧栏不展示后台链接，仅管理员知晓 `/#admin` 访问入口。

### 页面布局与交互设计

管理端内部采用清爽的左侧菜单 + 顶栏状态 + 主内容区标准中后台布局，共 **4 个一级菜单**：

1. **对局管理（`#admin/matches`，默认首页）**：
   - 顶部筛选栏：赛季选择、日期范围、禁用阵营、选手/主公搜索框、「+ 新增对局」主按钮、「刷新预测与检索缓存」辅助按钮。
   - 主体 `Table`：展示对局编号、赛季标签、日期与整点、禁用阵营、按 1~6 名排序的紧凑战果徽章（冠军高亮）、编辑与气泡确认删除操作。
   - 新增/编辑 `Drawer`（宽抽屉）：上方选择日期、整点小时（可一键自动生成标准 `match_id`）、归属赛季、禁用阵营；下方固定 6 行紧凑表格表单录入 1~6 号位的选手昵称（带历史选手 `AutoComplete` 自动补全防手误打错字）、所选主公下拉框、最终名次（实时校验 1~6 不重复）。
2. **维表配置（`#admin/dimensions`）**：
   - 使用 `Tabs` 聚合 **赛季管理**、**主公目录**、**禁用阵营** 三个页签，一屏集中维护，支持行内 `Switch` 快速上下架与引用数展示。
3. **审计日志（`#admin/audit`）**：
   - 分页展示所有管理操作时间、动作类型、操作摘要、目标对象、IP 与 `request_id`；点击「详情」弹出抽屉并排对比 `before_json` 与 `after_json` 快照。
4. **登录页（`#admin/login`）**：
   - 极简居中安全登录卡片，未登录或会话过期（`401`）自动跳转至此，登录成功后跳回 `#admin/matches`。

---

## 目录结构变更清单

```text
shopkeeper-agent/
├── .env.example                                  # [修改] 补充 DB 账号密码与 ADMIN_* 环境变量模板
├── pyproject.toml                                # [修改] 新增 pwdlib[argon2], pyjwt, sqlglot, slowapi
├── main.py                                       # [修改] 注册 slowapi 异常处理器与 admin_router
├── conf/
│   └── app_config.yaml                           # [修改] 数据库连接改为环境变量注入，新增 db_admin 与 db_admin_dw
├── docker/
│   ├── docker-compose.yaml                       # [修改] 存储与中间件端口收敛绑定至 127.0.0.1
│   └── mysql/
│       └── z_admin_security.sh                  # [新增] 容器首次启动建表后初始化 admin 库与最小权限双账号
├── app/
│   ├── api/
│   │   ├── admin_dependencies.py                 # [新增] 管理端专用 Session、JWT+CSRF 守卫、审计服务依赖
│   │   ├── lifespan.py                           # [修改] 初始化与关闭管理端连接池
│   │   └── routers/
│   │       └── admin_router.py                   # [新增] 认证、赛季/主公/阵营、对局 CRUD、审计与缓存接口
│   ├── clients/
│   │   └── mysql_client_manager.py               # [修改] 增加管理端读写连接池实例
│   ├── conf/
│   │   ├── admin_security_config.py              # [新增] 安全读取 ADMIN_* 环境变量（禁用 $ 展开）
│   │   └── app_config.py                         # [修改] 补充管理端数据库配置字段
│   ├── core/
│   │   └── sql_guard.py                          # [新增] sqlglot AST 只读与 5 张业务表白名单校验器
│   ├── repositories/
│   │   └── mysql/
│   │       ├── admin/
│   │       │   └── admin_audit_repository.py     # [新增] 操作审计写入与分页查询仓储
│   │       └── dw/
│   │           ├── dw_admin_repository.py        # [新增] 维表与 6 人对局事务级增删改查仓储
│   │           └── dw_mysql_repository.py        # [修改] validate() 与 run() 接入 sql_guard 防火墙
│   ├── scripts/
│   │   ├── hash_admin_password.py                # [新增] 交互式生成 Argon2id 密码哈希命令行工具
│   │   └── init_security_and_admin.py            # [新增] 针对存量 MySQL 一键建库建表与账号权限收敛脚本
│   └── services/
│       ├── admin_auth_service.py                 # [新增] Argon2id 恒定时间校验、防爆破锁、JWT 与 CSRF 服务
│       ├── admin_dw_service.py                   # [新增] 串联业务校验、事务写库、审计快照、缓存清理与 ES 增量同步
│       └── winrate_predict_service.py            # [修改] 增加 _mutation_version 与 invalidate_cache()
└── frontend/
    ├── package.json                              # [修改] 新增 antd, @ant-design/icons, @ant-design/v5-patch-for-react-19, dayjs
    └── src/
        ├── main.tsx                              # [修改] 按 #admin 前缀懒加载分流后台与前台应用
        └── admin/                                # [新增] 独立后台模块目录（打包自动切分为独立异步 Chunk）
            ├── AdminApp.tsx                      # 后台根壳、登录守卫与侧边导航布局
            ├── adminApi.ts                       # 统一封装带 credentials: 'include' 与 X-CSRF-Token 的请求客户端
            ├── types.ts                          # 管理端 TypeScript 类型定义
            └── pages/
                ├── LoginPage.tsx                 # 管理员安全登录页
                ├── MatchesAdminPage.tsx          # 对局列表与 6 人同场联动新增/编辑抽屉
                ├── DimensionsAdminPage.tsx       # 赛季 / 主公 / 阵营三合一维表配置页
                └── AuditLogsPage.tsx             # 审计流水列表与前后 JSON 快照对比抽屉
```

---

## 分步实施与验收计划

审核通过后，将严格按以下 **5 个原子步骤** 依次开发并验证：

1. **安全底座与 SQL 防火墙**：安装后端依赖，完成 `sql_guard.py` 只读拦截、配置文件脱敏、`docker-compose.yaml` 端口收敛，并编写执行 `init_security_and_admin.py` 验证只读账号物理无法执行 `DELETE/UPDATE` 且无法访问 `admin` 库。
2. **单管理员认证与审计服务**：实现 `hash_admin_password.py`、`admin_auth_service.py` 与 `admin_audit_repository.py`，联调验证登录限流、连续 5 次错误锁定、`HttpOnly` Cookie 下发与缺少 `X-CSRF-Token` 时的 `403` 拦截。
3. **维表与对局后端管理接口**：完成 `dw_admin_repository.py`、`admin_dw_service.py` 与 `admin_router.py`，补齐 `winrate_predict_service.invalidate_cache()` 与 ES 值域增量同步，验证 6 人对局事务校验、外键删除保护与审计快照写入。
4. **前端 Ant Design 懒加载管理台**：安装前端依赖，改造 `main.tsx` 按 `#admin` 异步分流，依次完成登录页、对局增删改页（含选手自动补全与 6 席位校验）、维表配置页与审计日志对比页。
5. **全链路构建与联调验收**：执行 `ruff check`、前端 `pnpm build`（确认 `antd` 独立拆包未混入前台主包）及端到端安全与功能自测。
