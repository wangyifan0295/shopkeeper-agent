# 系统地图阅读协议

## 三态定义（Universe）
- **live**：当前分支（`feature/wanxiang-chess-server`）实际运行的代码、表结构与配置，开发必须以此为准。
- **leftover**：历史参考或阶段脚本（如 `docs/plans/`、`app/scripts/` 一次性迁移脚本），仅在明确溯源时读取。
- **ghost**：已从完整版裁剪移除的能力（如 AI 智能问数、LangGraph、Qdrant、Elasticsearch、Meta 元数据库），严禁在当前分支基于它们实现功能。

## 阅读顺序
1. 先读 [effects/CONTEXT.md](effects/CONTEXT.md)，根据要改动的目标找到命中的对象卡与流程卡。
2. 只打开命中的卡片（每张卡片带 `path:line` 源码引用），禁止一次性读取全部 `objects/`。
3. 跳转到卡片 `## See` 指向的源码文件确认最新实现。

## 同步规则
- 代码与卡片冲突时，以代码为准，并在同次任务中修正卡片并更新 `verified` 日期与提交号。
- `_index.md` 由 `_tools/index.py` 自动生成，禁止手动编辑。
