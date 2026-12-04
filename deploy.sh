#!/bin/bash
# 上线脚本：CI 已把最新源码替换到 /opt/wanxiangqi（服务仍跑旧版），
# 确认要上线时在服务器上执行本脚本，完成依赖对齐 + 重启 + 健康检查。
# 用法：bash /opt/wanxiangqi/deploy.sh
set -e

cd /opt/wanxiangqi
export UV_DEFAULT_INDEX="https://mirrors.aliyun.com/pypi/simple/"

echo "[1/4] 依赖对齐（uv sync，无变化时秒过）..."
$HOME/.local/bin/uv sync --no-dev

echo "[2/4] 确保日志目录存在..."
mkdir -p logs

echo "[3/4] 重启后端加载新代码（停机约 3 秒）..."
systemctl restart wanxiangqi

echo "[4/4] 健康检查..."
sleep 6
curl -sf -o /dev/null http://127.0.0.1:8000/docs && echo "=== 上线完成，后端已运行新版本 ===" || {
  echo "!!! 健康检查失败，查看日志：journalctl -u wanxiangqi -n 30"
  exit 1
}
