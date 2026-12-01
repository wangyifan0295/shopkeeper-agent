# 后台管理端二期实施方案

本文档在一期后台管理端（安全底座、单管理员认证审计、维表与对局增删改）已上线的基础上，结合仓库内真实的数据采集脚本（[fetch_foxminer_matches.py](../../app/scripts/fetch_foxminer_matches.py)、[review_match_names.py](../../app/scripts/review_match_names.py)）与历史改名对账机制，遵循 **KISS（简洁至上）** 原则制定二期工程方案。

---

## 建设背景与目标

一期已解决「安全防护」与「单场手工增删改」，但日常高频赛事运营仍存在三处断点：
1. **外部新对局同步仍靠跑脚本**：需在终端串联拉取、分批文本核对、全量导库，且本地 JSON 账本（`canonical-renames.json`、`confirm-decisions.json`）维护繁琐。
2. **选手借号与改名场景缺乏可视化工具**：赛事中普遍存在「选手换小号（全局曾用名）」与「多人共用/借号参赛（单场指认）」两类不同语义的改名场景，急需在线区分处理。
3. **审计快照尚未形成一键恢复闭环**：`admin_audit_log` 虽已完整保存 `before_json`，但误删或改错后仍需人工对照 JSON 重填。

**二期核心目标**：将「外部增量采集 → 曾用名与借号指认审核 → 批量增量入库」、「选手历史战绩改名合并」、「审计快照一键还原」及「AI 问数知识库状态与重建」全部收拢进管理后台，彻底告别日常命令行手工运维。

---

## 核心业务痛点拆解

通过对存量采集代码与对账数据的梳理，二期设计必须精准匹配以下 **4 条真实业务事实**：

1. **增量拉取替代全量重刷**：[import_ace_matches.py](../../app/scripts/import_ace_matches.py) 原逻辑是 `DROP TABLE` 后全量重灌，会抹掉后台手工修正的数据；二期必须改为与 `dw.fact_match` 比对 `match_id`，**仅拉取并增量入库未收录的新场次**。
2. **严格区分「全局曾用名」与「单场借号」**：
   - **全局曾用名**：某小号固定归属一人（如 `世薄情好运版 → 世薄情`），后续所有场次遇到该名字都应自动映射；
   - **单场借号指认**：某场次某座位是他人借号代打（如 A 的号本场实际由 B 操作），**只能修改当前这一场的这一个座位**，绝不能写入全局映射污染后续场次。
3. **新棋手与新阵营平滑兜底**：外部接口若出现尚未收录到 `dim_lord` / `dim_faction` 的新棋手或新禁用阵营，不应像旧脚本那样直接抛异常中断，而是在审核页高亮提示并支持一键补录维表。
4. **历史改名合并需防同场撞人**：在库内将旧昵称批量归并到标准名时，若某一场旧昵称与目标标准名恰好同场竞技（例如借号同局），直接 UPDATE 会违反「同场 6 位选手不重复」不变式，必须先做冲突预检。

---

## 二期总体架构流转

```mermaid
flowchart LR
    subgraph Source["外部数据源"]
        Fox["foxminer.icu 历史接口"]
    end

    subgraph AdminStage["管理端采集与消歧层 (admin 库)"]
        Fetch["增量拉取服务 (过滤 dw 已存在 match_id)"]
        AliasMap["全局曾用名表 (player_alias_map)"]
        Staging["待审暂存队列 / 内存批次 + 单场指认"]
    end

    subgraph DW["核心数仓与索引层"]
        DWWrite["dw.fact_match + fact_match_player (增量事务入库)"]
        Audit["admin_audit_log (记录快照 + 支持一键还原)"]
        PredictES["胜率预测缓存失效 + ES 值域增量同步"]
        MetaBuild["Meta / Qdrant / ES 知识库异步重建"]
    end

    Fox --> Fetch --> Staging
    AliasMap --> Staging
    Staging -->|"人工点选确认"| DWWrite
    DWWrite --> Audit
    DWWrite --> PredictES
    Audit -->|"一键回滚"| DWWrite
```

---

## 功能模块详细设计

### 对局增量采集与审核台

新增一级菜单 **「采集审核」（`#admin/ingest`）**，将原本三步命令行脚本浓缩为同一页面的流水线操作：

1. **一键检查更新**：
   - 点击「拉取最新未入库对局」，后端分页拉取 `foxminer.icu/api/history/matches?mode=万象大赛` 摘要列表，排除 `dw.fact_match` 中已存在的 `match_id`。
   - 仅针对差集新场次拉取单场详情与最新 `players` 档案，并存入 `admin.ingest_staging_match` 待审暂存表（刷新页面或隔天继续审核不丢失进度）。
2. **直观的 `3 × 2` 待审卡片列表**：
   - 复用一期打磨好的 `3 × 2` 对齐战果网格展示每一场待审对局，自动按 `dim_season` 时间区间预填归属赛季。
   - 支持顶部切换筛选：`全部待审` / `含待确认异常` / `已就绪可直接入库`。
3. **勾选批量入库与忽略**：
   - 核对无误后支持「入库选中场次」或「一键入库全部无冲突场次」，在单个数据库事务内写入 `dw` 库，清理对应暂存行，写入批量入库审计日志，并自动刷新预测模型与 ES 索引。
   - 支持对测试赛或异常废局执行「忽略跳过」（记入已忽略列表，下次拉取不再重复弹出）。

### 三层昵称消歧与借号指认

每场待审对局的 6 个座位按优先级自动执行三层名字解析，并在座位卡片上用微标呈现来源：

1. **第一层：数据源 Identity 自动归一**：沿用 [fetch_foxminer_matches.py](../../app/scripts/fetch_foxminer_matches.py) 的 `identity` 唯一归属与个人档案逐场消歧逻辑。
2. **第二层：全局曾用名表（`player_alias_map`）映射**：自动将命中的固定小号/旧名替换为标准入库名（显示浅绿提示 `原名 → 标准名`）。
3. **第三层：点击座位弹出「快速指认浮层（Popover）」**：
   - 管理员点击任意座位，即可在带历史选手自动补全的输入框中指定真实选手，并二选一保存模式：
     - **仅限本场（借号/代打）**：仅更新该场暂存座位的 `final_player_name`，标记为 `本场指认`；
     - **设为全局曾用名**：更新本场的同时写入 `player_alias_map`，当前待审队列中所有同名的其他场次实时联动刷新。
   - 对于系统检测到 `[同名多人冲突]`、`[库外首次出现新昵称]` 或 `[未收录新棋手/阵营]` 的座位，自动加上醒目橙/红边框提醒优先核对。

### 选手曾用名与战绩合并

遵循简洁原则，不单独拆散菜单，直接在现有 **「维表配置」（`#admin/dimensions`）** 中新增第 4 个页签 **「选手映射」**：

1. **曾用名映射字典管理**：
   - 表格展示 `曾用名 / 小号` → `标准选手名`、备注（如「某主播小号」）、更新时间，支持关键词搜索、新增、编辑与删除。
   - 提供 **「导入本地存量映射」** 一次性工具脚本/按钮，将现有 `data/foxminer-data/canonical-renames.json` 中的 60+ 条规则无缝迁入 `admin.player_alias_map`。
2. **已入库历史战绩合并工具**：
   - 点击「合并历史选手昵称」弹窗，选择 `原昵称（from_name）` 与 `目标标准名（to_name）`。
   - **安全预检（Dry-Run）**：先返回将受影响的历史场次数、涉及赛季及具体对局列表；若发现某一场同时存在 `from_name` 和 `to_name`（同场冲突），明确标红列出冲突场号并阻止盲目合并，引导先去对局管理单独核实那一场。
   - **事务合并与完整快照**：确认后在单事务内更新 `fact_match_player.player_name`，把所有被修改的 `(match_id, seat)` 明细存入 `admin_audit_log.before_json`，并立即刷新预测缓存与 ES 值域。

### 审计快照一键回滚还原

升级现有 **「审计日志」（`#admin/audit`）** 详情抽屉，打通数据容错最后一公里：

- 支持回滚的动作类型：`match.delete`（误删对局）、`match.update`（误改对局）、`player.merge`（误合并选手名）。
- **安全回滚机制**：
  - `match.delete` 还原：检查原 `match_id` 当前未被占用且关联赛季/棋手/阵营有效后，按 `before_json` 原样插回 `fact_match` 与 6 条 `fact_match_player`。
  - `match.update` 还原：对比当前库内状态，事务内用该条日志的 `before_json` 覆盖恢复，同时把覆盖前的状态记入新生成的 `match.restore` 审计流水（回滚操作本身同样留痕可逆）。
  - `player.merge` 还原：依据 `before_json` 中精确记录的 `(match_id, seat, old_name)` 列表逐座精准还原，绝不误伤目标选手原本自己的场次！

### 问数知识库在线运维

在「维表配置」或顶栏系统菜单提供轻量的 **「问数知识库」** 运维页签：

- **三库状态概览**：实时读取并展示 Meta MySQL（已登记表数、字段数、指标数）、Qdrant（字段向量数、指标向量数）、Elasticsearch（值域词条总数）健康状态。
- **指标口径只读浏览与异步全量同步**：展示当前 [meta_config.yaml](../../conf/meta_config.yaml) 中的 6 大核心指标口径与别名；提供带进程互斥锁（`asyncio.Lock`）与冷却保护的「全量同步元数据知识库」按钮，顺带将 [meta_config.yaml](../../conf/meta_config.yaml) 中残留的旧称谓统一优化为「棋手」主口径（保留「主公」在 `alias` 别名列表中，兼顾用户自然语言提问习惯）。

---

## 新增库表与接口设计

### 管理库新增表结构

全部建在物理隔离的 `admin` 库中（前台只读账号 `dw_readonly` 物理不可见，不影响现有 5 张数仓表结构）：

```sql
-- 1. 选手全局曾用名与小号映射表
CREATE TABLE IF NOT EXISTS admin.player_alias_map (
    alias_name     VARCHAR(50)  PRIMARY KEY COMMENT '曾用名或小号昵称',
    canonical_name VARCHAR(50)  NOT NULL COMMENT '归一后的标准选手昵称',
    note           VARCHAR(255) NOT NULL DEFAULT '' COMMENT '备注说明',
    updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_canonical (canonical_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='选手全局曾用名映射表';

-- 2. 外部增量采集待审暂存表（支持跨会话分批核对与忽略废局）
CREATE TABLE IF NOT EXISTS admin.ingest_staging_match (
    match_id        VARCHAR(32) PRIMARY KEY COMMENT '外部对局唯一键，如 2026-12-01T20-万象大赛',
    status          VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT '状态：pending=待审 / ignored=已忽略',
    season          VARCHAR(16) NOT NULL COMMENT '预判归属赛季编码',
    match_date      DATE        NOT NULL COMMENT '本地对局日期',
    slot_hour       TINYINT     NOT NULL COMMENT '本地对局整点 0-23',
    banned_faction  VARCHAR(20) NULL     COMMENT '禁用阵营',
    raw_seats_json  JSON        NOT NULL COMMENT '原始抓取与身份消歧标签明细（6 席位）',
    seats_json      JSON        NOT NULL COMMENT '当前待入库席位明细（含人工借号指认或映射结果）',
    has_warning     TINYINT     NOT NULL DEFAULT 0 COMMENT '是否含同名冲突/新棋手等需重点核对项',
    fetched_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_status_date (status, match_date DESC, slot_hour DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='外部采集对局待审暂存表';
```

### 二期新增接口清单

全部挂载于 `/api/admin` 守卫（`HttpOnly` Cookie JWT + `X-CSRF-Token`）之下：

| 模块 | 方法与路径 | 功能说明 |
| :--- | :--- | :--- |
| **采集审核** | `POST /api/admin/ingest/fetch` | 从外部数据源增量拉取未入库对局写入暂存表（带互斥锁与限流） |
| | `GET  /api/admin/ingest/staging` | 分页查看待审/已忽略对局列表及冲突统计计数 |
| | `PATCH /api/admin/ingest/staging/{match_id}/seat` | 指认单场某座位选手（可选仅本场借号，或同步写入全局曾用名） |
| | `POST /api/admin/ingest/commit` | 将勾选的待审对局在单事务内批量校验入库 `dw`，刷新缓存与 ES |
| | `POST /api/admin/ingest/ignore` | 批量标记废局为 `ignored`（或恢复为 `pending`） |
| **选手映射** | `GET  /api/admin/player-aliases` | 查询全局曾用名映射列表（支持关键词过滤） |
| | `POST /api/admin/player-aliases` | 新增或更新一条曾用名映射（同步刷新待审暂存表中的未审记录） |
| | `DELETE /api/admin/player-aliases/{alias}` | 删除一条曾用名映射 |
| | `POST /api/admin/players/merge-preview` | 预览合并两个已入库选手昵称的影响场次与同场冲突检测 |
| | `POST /api/admin/players/merge` | 事务执行历史选手战绩合并并记录可逆审计快照 |
| **审计回滚** | `POST /api/admin/audit-logs/{log_id}/restore` | 根据指定审计流水的 `before_json` 事务级一键还原数据 |
| **知识库运维** | `GET  /api/admin/knowledge/status` | 查询 Meta MySQL / Qdrant / ES 当前索引规模与健康状态 |
| | `POST /api/admin/knowledge/rebuild` | 异步触发元数据知识库重建并查询最近一次执行状态 |

---

## 前端菜单与页面规划

保持管理端左侧导航极简克制（仅 **4 个一级菜单**）：

1. **对局管理（`#admin/matches`）**：一期已上线，保持不变。
2. **采集审核（`#admin/ingest`，二期新增）**：顶部「拉取新对局」+ 冲突过滤条 + `3 × 2` 待审战果网格（点击任意选手徽章即刻弹出借号/曾用名指认浮层）+ 底部/顶部批量入库操作栏。
3. **维表配置（`#admin/dimensions`，二期扩展页签）**：在现有 `赛季管理 / 棋手目录 / 禁用阵营` 旁新增 **`选手映射`**（含历史战绩合并按钮）与 **`问数知识库`** 两个页签。
4. **审计日志（`#admin/audit`，二期增强）**：在审计详情抽屉右上角为可逆动作新增 **「还原至变更前状态」** 按钮与二次确认弹窗。

---

## 安全与一致性保障

- **防 SSRF 与外部请求安全**：采集客户端严格固定请求白名单域名（`https://foxminer.icu/api/history`），禁止前端传入任意 URL，设置严格超时（`15s`）与响应体积上限，并对所有外部返回的字符串经 Pydantic 长度与字符校验后再入暂存表。
- **防重入互斥锁**：外部抓取与知识库向量重建均通过进程级 `asyncio.Lock` 保护，运行期间重复点击直接返回 `409 任务执行中`，防止并发打满外部接口或向量库。
- **幂等与精准回滚**：`player.merge` 快照精确到受影响的每一行 `(match_id, seat, before_name)`，保证合并后即使后悔也能 100% 无损拆回原状，绝不污染目标选手的原有战绩。

---

## 分阶段开发计划

为保持每次迭代小步快跑、随时可用，建议按以下 **3 个独立子阶段** 推进（你也可以任选其中最需要的部分先做）：

| 阶段 | 核心交付内容 | 预计改动规模 |
| :--- | :--- | :--- |
| **阶段 2.1：审计一键还原 + 选手映射与合并** | 建 `player_alias_map` 表并导入存量 JSON、实现历史选手冲突预检与合并、打通审计日志详情页一键回滚还原 | 小（闭环快、立竿见影） |
| **阶段 2.2：外部增量采集与借号审核台** | 建 `ingest_staging_match` 表、下沉 Foxminer 增量抓取与三层消歧服务、上线 `#admin/ingest` 可视化点选审核入库页 | 中（彻底替代命令行采集脚本） |
| **阶段 2.3：问数知识库状态与在线同步** | 优化 `meta_config.yaml` 棋手主口径描述、上线三库索引健康统计与后台异步重建按钮 | 小（完善 AI 问数运维） |
