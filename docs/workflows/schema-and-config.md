# 库表与配置变更契约

单一职责：保证数据库 Schema、环境变量模板、应用配置与初始化脚本四处同源一致，不破坏安全边界。

## Inputs
- Reference (every run): `../../AGENTS.md`
- Reference (every run): [../map/objects/domain/dw-schema.md](../map/objects/domain/dw-schema.md)
- Reference (every run): [../map/objects/domain/admin-schema.md](../map/objects/domain/admin-schema.md)
- Reference (every run): [../map/objects/backend/mysql-pools.md](../map/objects/backend/mysql-pools.md)

禁止加载：实际生产密钥文件（`.env` / `.env.admin` 禁止写入文档或提交到 Git）。

## Process
1. **表结构变更**：
   - `dw` 库变更同步更新 `docker/mysql/dw.sql` 与对应 `app/repositories/mysql/dw/`。
   - `admin` 库变更同步更新 `docker/mysql/z_admin_security.sh`、`app/scripts/init_security_and_admin.py` 与对应 `app/repositories/mysql/admin/`。
   - 准备可在存量生产库安全执行的幂等增量 SQL（CI 不会自动迁移线上数据库）。
2. **环境变量变更**：
   - 数据库/LLM 变量同步更新 `.env.example` 与 `conf/app_config.yaml`（使用 `${oc.env:...}` 引用，零明文）。
   - 管理端认证变量同步更新 `.env.admin.example` 与 `app/conf/admin_security_config.py`。
   - **安全红线**：`.env.admin` 绝不挂载进 `docker/docker-compose.yaml`。
3. 同步更新 `docs/map/objects/domain/` 对应对象卡。

## Outputs
- 同步更新后的 SQL / 初始化脚本 / 配置模板 / Repository 与 `docs/map/` 卡片。
- 若涉及线上存量库变更，在回复中明确给出待人工执行的增量 SQL。

## Check
1. 检查 `git diff` 确认无任何明文密码、API Key、`.env` 或 `.env.admin` 被纳入跟踪。
2. 运行 `uv run ruff check app main.py`。
3. 运行 `python -I docs/map/_tools/links.py`（必须 0 broken）。
