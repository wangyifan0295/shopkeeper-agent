# 系统地图卡片规范（Schema）

本目录仅允许两类内容卡片：`object`（名词卡）与 `process`（流程卡），均使用 kebab-case 文件名。

## 对象卡（`type: object`）
模板：[`_templates/object.md`](../_templates/object.md)

Frontmatter 必填字段：
- `type: object`
- `title`: 中文简短标题（用于自动生成 `_index.md`）
- `description`: 一句话职责概括
- `cluster`: 所属簇（`domain` / `backend` / `frontend`）
- `universe`: `live` / `leftover` / `ghost`
- `status`: `stub` / `verified` / `stale`（标记 `verified` 时需附 `verified_at` 与 `commit`）
- `entity`: 主归属源码路径（相对仓库根）

正文必填段落：一句话定位、`## Why this shape`、`## Shape`（带 `path:line` 引用）、`## Connected to`、`## If you change this`（一阶 `Hits` / `Does not hit`）、`## Surfaces`、`## See`。

## 流程卡（`type: process`）
模板：[`_templates/process.md`](../_templates/process.md)

Frontmatter 必填字段：
- `type: process`
- `title`: 中文简短标题
- `description`: 一句话流程概括
- `status`: `stub` / `verified` / `stale`
- `consumes`: 相对路径数组（指向消费的对象卡 `.md`）
- `produces`: 相对路径数组（指向产出的对象卡 `.md`）

正文必填段落：一句话定位、`## Input → Movement → Output`、`## Why this shape`、`## Steps`（带 `path:line`）、`## If you change this`、`## Surfaces`、`## See`。
