#!/bin/bash
# MySQL 容器首次启动时的安全初始化脚本（docker-entrypoint-initdb.d 专用）
#
# 命名以 z_ 开头，确保在 dw.sql 与 meta.sql 建表完成后最后执行：
#   1. 创建管理端审计库 admin 与 admin_audit_log 表
#   2. 创建最小权限只读账号 dw_readonly（仅 dw 库 5 张已建业务表的 SELECT）
#   3. 创建管理端读写账号 admin_rw（dw / admin / meta 三库读写）
# 口令直接读取 docker-compose env_file 注入的项目根 .env 变量。
# 已有数据卷的存量环境请改用 uv run python -m app.scripts.init_security_and_admin 幂等加固。
set -euo pipefail

DW_RO_PW="${DW_READONLY_PASSWORD:-${MYSQL_DW_READONLY_PASSWORD:-}}"
ADMIN_PW="${ADMIN_RW_PASSWORD:-${MYSQL_ADMIN_RW_PASSWORD:-}}"

if [ -z "${DW_RO_PW}" ] || [ -z "${ADMIN_PW}" ]; then
  echo "z_admin_security.sh: 请在项目根 .env 中配置 DW_READONLY_PASSWORD 与 ADMIN_RW_PASSWORD" >&2
  exit 1
fi

for _pw in "${DW_RO_PW}" "${ADMIN_PW}"; do
  case "${_pw}" in
    *[\'\\]*)
      echo "z_admin_security.sh: 口令不能包含单引号或反斜杠（可改用字母数字与 -_ 组合）" >&2
      exit 1
      ;;
  esac
done

MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-}" mysql -uroot <<SQL
SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS dw    DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE DATABASE IF NOT EXISTS meta  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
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

CREATE USER IF NOT EXISTS 'dw_readonly'@'%' IDENTIFIED BY '${DW_RO_PW}';
GRANT SELECT ON dw.dim_season        TO 'dw_readonly'@'%';
GRANT SELECT ON dw.dim_faction       TO 'dw_readonly'@'%';
GRANT SELECT ON dw.dim_lord          TO 'dw_readonly'@'%';
GRANT SELECT ON dw.fact_match        TO 'dw_readonly'@'%';
GRANT SELECT ON dw.fact_match_player TO 'dw_readonly'@'%';

CREATE USER IF NOT EXISTS 'admin_rw'@'%' IDENTIFIED BY '${ADMIN_PW}';
GRANT ALL PRIVILEGES ON dw.*    TO 'admin_rw'@'%';
GRANT ALL PRIVILEGES ON admin.* TO 'admin_rw'@'%';
GRANT ALL PRIVILEGES ON meta.*  TO 'admin_rw'@'%';

FLUSH PRIVILEGES;
SQL

echo "z_admin_security.sh: 管理审计库与最小权限双账号初始化完成"
