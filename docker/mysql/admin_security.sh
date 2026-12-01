#!/bin/bash
# MySQL 容器首次启动时的安全初始化脚本（docker-entrypoint-initdb.d 专用）
#
# 职责：创建管理端审计库 admin 与 admin_audit_log 表、创建最小权限双账号：
#   - dw_readonly：仅 dw 库 5 张业务表的 SELECT，供前台只读池使用
#   - admin_rw   ：dw / admin / meta 三库读写，仅注入给 /api/admin/* 路由
# 口令来自 docker-compose 透传的环境变量，与项目根 .env 保持一致。
# 已有数据卷的存量环境请改用 uv run python -m app.scripts.init_security_and_admin 幂等加固。
set -euo pipefail

# SQL 字符串字面量防护：口令含单引号或反斜杠会破坏内嵌 DDL，直接拒绝
for _pw in "${MYSQL_DW_READONLY_PASSWORD}" "${MYSQL_ADMIN_RW_PASSWORD}"; do
  case "${_pw}" in
    *[\'\\]*)
      echo "admin_security.sh: 口令不能包含单引号或反斜杠（可改用字母数字与 -_ 组合）" >&2
      exit 1
      ;;
  esac
done

mysql <<SQL
SET NAMES utf8mb4;

-- 本脚本按字母序先于 dw.sql / meta.sql 执行，先保证目标库存在再授权
CREATE DATABASE IF NOT EXISTS dw   DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE DATABASE IF NOT EXISTS meta DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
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

CREATE USER IF NOT EXISTS 'dw_readonly'@'%' IDENTIFIED BY '${MYSQL_DW_READONLY_PASSWORD}';
GRANT SELECT ON dw.dim_season        TO 'dw_readonly'@'%';
GRANT SELECT ON dw.dim_faction       TO 'dw_readonly'@'%';
GRANT SELECT ON dw.dim_lord          TO 'dw_readonly'@'%';
GRANT SELECT ON dw.fact_match        TO 'dw_readonly'@'%';
GRANT SELECT ON dw.fact_match_player TO 'dw_readonly'@'%';

CREATE USER IF NOT EXISTS 'admin_rw'@'%' IDENTIFIED BY '${MYSQL_ADMIN_RW_PASSWORD}';
GRANT ALL PRIVILEGES ON dw.*   TO 'admin_rw'@'%';
GRANT ALL PRIVILEGES ON admin.* TO 'admin_rw'@'%';
GRANT ALL PRIVILEGES ON meta.* TO 'admin_rw'@'%';

FLUSH PRIVILEGES;
SQL

echo "admin_security.sh: 管理审计库与最小权限双账号初始化完成"
