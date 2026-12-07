# 发版与上线检查契约

单一职责：确保 `feature/wanxiang-chess-server` 分支在推送 CI 与服务器人工上线前满足所有运行前置条件。

## Inputs
- Reference (every run): `../../AGENTS.md`
- Reference (every run): [../../README.md](../../README.md)
- Reference (every run): [../map/processes/ci-and-deploy.md](../map/processes/ci-and-deploy.md)

## Process
1. 核对当前分支为 `feature/wanxiang-chess-server`，且未引入完整版（Qdrant / ES / LangGraph）依赖。
2. 本地执行后端 Lint 与前端生产构建校验。
3. 核对是否包含数据库表结构变更；如有，提前整理好服务器手动执行的增量 SQL。
4. 明确告知上线路径：
   - `git push` 触发 `.github/workflows/deploy.yml`：构建前端 `dist` 并覆盖 `/opt/wanxiangqi`（前端即时生效，后端进程不重启）。
   - 后端有改动（或不确定影响面）时，在服务器执行 `bash /opt/wanxiangqi/deploy.sh` 完成依赖对齐、重启与健康检查。
   - 若需回滚：`git revert <commit>` 后 push，再在服务器执行 `bash /opt/wanxiangqi/deploy.sh`。

## Outputs
- 通过全部门禁校验的可推送提交，以及清晰的上线/库表变更操作提示。

## Check
1. `uv run ruff check app main.py` 返回 0。
2. `pnpm -C frontend build` 返回 0。
3. `python -I docs/map/_tools/links.py` 与 `python -I docs/map/_tools/links.py docs/workflows` 均返回 0。
4. `git status` 确认无敏感文件或临时构建产物误提交。
