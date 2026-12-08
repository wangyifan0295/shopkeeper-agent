<div align='center'>
  <h1 style="margin-top: 15px;">万象棋数据工作台 · 服务器版</h1>
  <h4><b>feature/wanxiang-chess-server</b></h4>
  <p><em>万象棋王牌对决的胜率预测与对局数据平台——面向 4G 小内存云服务器的精简部署分支</em></p>
</div>

<div align='center'>

![Python](https://img.shields.io/badge/Python-3.14-3776AB.svg?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react&logoColor=black)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1.svg?logo=mysql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED.svg?logo=docker&logoColor=white)

</div>

> **分支定位**：本分支是 [feature/wanxiang-chess](../tree/feature/wanxiang-chess)（完整版，含 AI 智能问数）的**服务器精简线**。为在 4G 内存云服务器上稳定运行，移除了智能问数模块及其专属基础设施（Qdrant / Elasticsearch / Embedding），收敛为 **MySQL 单容器 + FastAPI 后端 + React 前端** 的极简形态，常驻内存约 0.9G。日常功能开发请在完整版分支进行，本分支只承接"上服务器"的部署裁剪。

## 🧾 与完整版的差异

| 完整版（feature/wanxiang-chess） | 本分支（服务器版） |
| --- | --- |
| AI 智能问数（LangGraph 12 节点 + AG-UI 流式前端） | ❌ 整体移除 |
| Qdrant 向量库、Elasticsearch 值域索引、TEI Embedding、Kibana | ❌ 整体移除（连带管理端值域同步与知识库页签） |
| meta 元数据库（AI 的数据字典） | ❌ 移除 |
| Docker 基础设施 5 容器，约 4.7G 内存 | ✅ 仅 MySQL 1 容器，约 0.9G 内存 |
| 依赖含 langgraph / jieba / qdrant-client / elasticsearch | ✅ 精简至 18 项直接依赖 |
| 前端 6 视图（含对话） | ✅ 5 视图（数据大盘 / 胜率预测 / 选手榜 / 棋手榜 / 对局记录） |

保留的核心能力：**全部数据面板、OpenSkill + Plackett-Luce 胜率预测、AI 赛前点评（大模型链路保留）、管理端全套（认证 / 维表 / 采集审核 / 选手映射 / 审计还原）**。

## 🏗️ 系统架构

```text
浏览器 ──► nginx :8080（同源反代）
             ├── 静态文件 → frontend/dist（React 19 + Vite + Tailwind）
             └── /api/*   → uvicorn 127.0.0.1:8000（systemd 常驻，单进程）
                               ├── 前台只读链路 → MySQL dw 库（wxq_dw_readonly，物理只读账号）
                               ├── 管理端读写链路 → MySQL dw / admin 库（wxq_admin_rw）
                               ├── 认证 → Argon2id 口令哈希 + JWT Cookie + CSRF + 登录限流
                               ├── 胜率预测 → OpenSkill 校准天梯 + Plackett-Luce 全排列精确求解（numpy）
                               ├── AI 赛前点评 → 智谱 BigModel（LangChain，唯一保留的 LLM 消费点）
                               └── 外部数据 → foxminer.icu 白名单接口（对局历史 + 实时名单）

Docker：仅 mysql 8.0 一个容器（127.0.0.1:3306）
```

## ✨ 功能清单

**前台（5 视图）**

- **数据大盘**：赛季维度的对局量 / 选手规模 / 阵营胜率分布总览
- **胜率预测**：选 6 人出赛前胜率（吃鸡率 / 前三率严格归一），支持 foxminer 实时名单一键回填、AI 赛前点评
- **选手榜**：分页 / 搜索 / 排序，点进选手详情看分棋手胜率与近期对局
- **棋手榜**：23 位棋手的吃鸡率 / 前三率 / 登场次数
- **对局记录**：按赛季 / 阵营 / 选手筛选，行内展开六人战果

**管理端（`/admin` 入口）**

- 单管理员认证：Argon2id + HttpOnly Cookie JWT + CSRF 双重校验 + 登录限流 + 防爆破锁
- 维表配置：赛季窗口 / 棋手目录 / 禁用阵营 / 选手曾用名映射（含存量账本导入、历史合并 Dry-Run 预检）
- 采集审核台：foxminer 增量拉取 → 三层消歧（identity → 映射 → 人工指认）→ 单事务批量入库，支持忽略废局
- 审计日志与一键还原：全链路 before/after 快照，match / merge 误操作可回滚

## 🚀 首次部署（Linux 服务器）

仅在拿到一台全新服务器时走一遍；之后的日常更新见下一节「CI 半自动部署」。

前置：Docker + docker compose 插件、uv、nginx；防火墙 / 安全组放行 8080；SELinux 执行 `setsebool -P httpd_can_network_connect 1`。

```bash
# 1. 解包项目到 /opt/wanxiangqi（或任意目录，下同）
mkdir -p /opt/wanxiangqi
tar -xzf shopkeeper-agent.tar.gz -C /opt/wanxiangqi --strip-components=1

# 2. 配置两份环境文件（模板见 .env.example / .env.admin.example）
#    .env       —— 数据库账号口令（root / 只读 / 管理读写）+ LLM API key
#    .env.admin —— 管理端网页登录四件套（Argon2 哈希用脚本生成，绝不进容器）
cp .env.example .env && cp .env.admin.example .env.admin
vi .env .env.admin

# 3. 起 MySQL（首启自动建库建表建账号，口令全部来自 .env）
cd /opt/wanxiangqi/docker
docker compose up -d

# 4. 装后端依赖（国内服务器配镜像源）
cd /opt/wanxiangqi
export UV_PYTHON_INSTALL_MIRROR="https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone"
export UV_DEFAULT_INDEX="https://mirrors.aliyun.com/pypi/simple/"
uv sync --no-dev

# 5. systemd 常驻（单进程：内存版限流器不支持多 worker）
cat > /etc/systemd/system/wanxiangqi.service <<'EOF'
[Unit]
Description=wanxiangqi backend (FastAPI)
After=network.target docker.service
Requires=docker.service

[Service]
WorkingDirectory=/opt/wanxiangqi
ExecStart=/opt/wanxiangqi/.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now wanxiangqi

# 6. nginx 同源反代（静态 + /api，前端零 CORS 配置）
cat > /etc/nginx/conf.d/wanxiangqi.conf <<'EOF'
server {
    listen 8080 default_server;
    server_name _;
    client_max_body_size 20m;
    root /opt/wanxiangqi/frontend/dist;
    index index.html;
    location / { try_files $uri $uri/ /index.html; }
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 120s;
    }
}
EOF
sed -i 's/ default_server;/;/' /etc/nginx/nginx.conf   # 摘掉系统自带欢迎页的标记
nginx -t && systemctl enable --now nginx
```

浏览器访问 `http://服务器IP:8080` 即工作台，`http://服务器IP:8080/admin` 进管理端。

## 🔄 日常更新：CI 半自动部署

push 到本分支即触发 [GitHub Actions](.github/workflows/deploy.yml) 自动同步源码；**上线时机人工控制**——CI 只替换文件不重启，服务全程在线。

```text
git push（feature/wanxiang-chess-server）
   ↓ 自动（约 1 分钟）
CI：检出 → 构建前端（GitHub 构建机现场编译 dist，服务器无需 Node）
    → 打包 → scp 上传 → 解包覆盖 /opt/wanxiangqi
   【此时磁盘是新代码，运行中的服务仍是旧版】
   ↓ 想上线的时候（人工）
服务器：bash /opt/wanxiangqi/deploy.sh
   ↓ 自动（停机约 3 秒）
uv sync 依赖对齐 → systemctl restart → 健康检查 200 → 完成
```

**一次性准备**（新服务器 / 重新生成密钥时）：

```bash
# 服务器：生成 CI 专用密钥对（专钥专用，吊销只删 authorized_keys 一行）
ssh-keygen -t ed25519 -f ~/.ssh/deploy_key -N "" -C "github-actions"
cat ~/.ssh/deploy_key.pub >> ~/.ssh/authorized_keys
cat ~/.ssh/deploy_key   # 整段私钥（含 BEGIN/END 行）

# GitHub 仓库网页：Settings → Secrets and variables → Actions 建两个秘密
#   SSH_KEY  = 上面整段私钥（换行是格式的一部分，原样粘贴）
#   SSH_HOST = 服务器公网 IP
```

**上线时机口诀**：前端随 CI 自动生效（nginx 现读磁盘）；后端必须敲 `deploy.sh` 才生效（进程重启才认领新代码）。分不清某次改动算前端还是后端时，**每次 push 后都敲一遍 deploy.sh 即永远正确**。

**回滚**：`git revert <提交>` 后 push，CI 自动把上一版源码同步过去，再敲一次 `deploy.sh` 即恢复。

**分工边界**：CI 只替换代码文件——`.env` / `.env.admin`（不在 git 内）、MySQL 数据卷、`logs/` 均不受影响；数据库表结构变更仍需手动在服务器执行 SQL。

## 🛠️ 本地开发（本分支）

```bash
uv sync --no-dev
docker compose -f docker/docker-compose.yaml up -d   # 仅起 MySQL
uv run fastapi dev main.py                            # 后端 :8000
cd frontend && pnpm install && pnpm dev              # 前端 :5173（/api 代理到 8000）
```

管理端口令哈希生成：`uv run python -m app.scripts.hash_admin_password`

存量 MySQL 账号与 `.env` 幂等同步（改口令后重跑即可）：`uv run python -m app.scripts.init_security_and_admin`

## 📁 项目结构（本分支）

```text
├── app/
│   ├── api/              # FastAPI 路由（stats / predict / admin）、依赖注入、生命周期
│   ├── clients/          # MySQL 连接池管理器（dw 只读池 / admin 读写池 / 审计池）
│   ├── conf/             # 配置 dataclass 与加载（OmegaConf + oc.env 引用）
│   ├── core/             # 日志、request_id 上下文、LLM 实例（预测点评用）
│   ├── repositories/     # MySQL 数据访问层（stats / predict / admin / ingest / audit）
│   ├── scripts/          # 管理端口令工具、账号加固、数据导入与核对脚本
│   └── services/         # 统计、胜率预测、管理端写服务、采集服务、foxminer 客户端
├── .github/workflows/    # CI 流水线：push 即构建前端并同步源码到服务器（不重启）
├── conf/                 # app_config.yaml（账号名口令全部 ${oc.env:...} 引用 .env）
├── deploy.sh             # 人工上线脚本：uv sync → restart → 健康检查（时机自控）
├── docker/               # compose（仅 MySQL）+ 建表 SQL + 首启账号初始化脚本
├── frontend/             # React 19 工作台（5 视图）+ AntD 管理端（/admin 懒加载）
├── main.py               # FastAPI 应用入口
└── pyproject.toml        # 18 项直接依赖（uv 管理）
```

## 🔐 安全设计要点

- **口令单一真相源**：全部数据库口令只存 `.env`，compose 与代码零明文；账号名可经 `DW_READONLY_USER` / `ADMIN_RW_USER` 变量改名
- **配置分家**：管理端登录配置在 `.env.admin`（Argon2 哈希含 `$`，不注入任何容器，规避 compose env_file 插值），仅后端进程读取
- **最小权限双账号**：前台物理只读（引擎层拒绝写），管理端读写独立账号，审计库独立
- **首启自动初始化**：`docker/mysql/z_admin_security.sh` 在数据卷首次创建时建账号与审计表；存量卷用幂等脚本加固
- **端口收敛**：MySQL 只绑 127.0.0.1，后端只监听回环，公网唯一入口是 nginx :8080

## 📜 数据口径与来源

- 对局数据：foxminer.icu 历史接口 + 实时名单（白名单域名、频控、体积上限）
- 选手命名：以人工核对为准（曾用名映射 admin.player_alias_map，采集保留原始昵称仅标警告）
- 胜率口径：吃鸡率之和 = 100%、前三率之和 = 300%（Plackett-Luce 全排列精确求解）

## 📌 完整版说明

需要 AI 智能问数（自然语言查数、混合检索、LangGraph 工作流）请切至 [feature/wanxiang-chess](../tree/feature/wanxiang-chess) 分支。两个分支的 `.env` 变量互为超集（本分支多出的 `DB_META_*` 行完整版才消费，留在本分支无害）。
