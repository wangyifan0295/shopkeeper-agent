# 万象棋数据工作台前端

对应后端 `feature/wanxiang-chess-server` 分支的前端应用，包含前台数据工作台（5 视图 + 2 详情页）与 `/#admin` 懒加载管理端，技术栈为 React 19 + Vite + Tailwind CSS + Ant Design（仅管理端）+ pnpm。

## 本地开发

```bash
cd frontend
pnpm install
pnpm dev
```

开发代理默认将 `/api` 转发至 `http://127.0.0.1:8000`（见 `vite.config.ts`）。

## 常用检查

```bash
pnpm lint    # TypeScript 类型检查（tsc --noEmit）
pnpm build   # 类型检查 + 生产构建（输出到 dist/）
```

如需自定义后端地址，复制 `.env.example` 为 `.env` 后调整 `VITE_DEV_PROXY_TARGET` 或 `VITE_API_BASE_URL`。完整部署与架构说明请见根目录 [README.md](../README.md)。
