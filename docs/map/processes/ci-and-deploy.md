---
type: process
title: CI 源码同步与人工上线
description: Push 触发 GitHub Actions 编译前端并替换服务器源码，上线时机由服务器人工执行 deploy.sh 控制
status: verified
verified_at: 2026-12-07
commit: 5b6776d
consumes: [../objects/frontend/workbench-views.md, ../objects/backend/api-routers.md]
produces: [../objects/backend/mysql-pools.md]
---

# CI 源码同步与人工上线

实现 `feature/wanxiang-chess-server` 分支低风险半自动发布：CI 自动构建前端并同步代码，后端重启由人工按需触发。

## Input → Movement → Output
输入为推送到 `feature/wanxiang-chess-server` 分支的 Git 提交。GitHub Actions 在构建机编译 `frontend/dist` 并通过 SSH 覆盖 `/opt/wanxiangqi`（不重启服务）；人工确认上线时在服务器运行 `deploy.sh`。输出为无感生效的前端静态资源与重启健康检查通过的后端服务。

## Why this shape
4G 云服务器不装 Node.js，前端编译交给 GitHub 构建机；CI 与重启解耦，确保 push 不会在直播高峰期意外中断服务；`.env` / `.env.admin` 与 MySQL 数据卷不在打包范围内，避免覆盖生产配置。

## Steps
1. 推送触发：push 到 `feature/wanxiang-chess-server` 触发 `.github/workflows/deploy.yml`（`:6`）。
2. 构建打包：CI 执行 `pnpm -C frontend build`（`:36-37`），排除 `.git` 与 `node_modules` 打包至 `/tmp/deploy.tar.gz`（`:42`）。
3. 源码同步：scp 上传并解压覆盖 `/opt/wanxiangqi`（`:50-54`），此时 nginx 直接读取新前端 `dist/`，后端仍跑旧进程。
4. 人工上线：SSH 登录服务器执行 `bash /opt/wanxiangqi/deploy.sh`（`deploy.sh:1`），依次完成 `uv sync --no-dev`、`systemctl restart wanxiangqi` 与 `http://127.0.0.1:8000/docs` 200 健康检查（`:11-21`）。

## If you change this
- **Hits:** `.github/workflows/deploy.yml`、`deploy.sh`、`README.md`
- **Does not hit:** 服务器上已有的 `.env`、`.env.admin`、MySQL 数据卷与 `logs/`（数据库结构变更仍需手动执行 SQL）

## Surfaces
| Surface | Role |
| --- | --- |
| GitHub Actions | 自动构建前端并同步源码 |
| 生产服务器 `/opt/wanxiangqi` | nginx 静态托管 + systemd 后端常驻 |

## See
- Source: [.github/workflows/deploy.yml](../../../.github/workflows/deploy.yml)
- Script: [deploy.sh](../../../deploy.sh)
- Guide: [README.md](../../../README.md)
