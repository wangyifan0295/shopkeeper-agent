#!/bin/bash
# MySQL 容器首次启动时的账号统一初始化脚本（docker-entrypoint-initdb.d 专用）
#
# 命名以 z_ 开头，确保在 dw.sql 与 meta.sql 建表完成后最后执行：
#   1. 创建管理端独立审计库 admin 与审计/映射/待审三张业务表；
#   2. 创建 meta 库账号（缺省 didilili，AI 问数链路的数据字典连接）；
#   3. 创建最小权限只读账号（缺省 dw_readonly，仅 dw 库 5 张业务表 SELECT）；
#   4. 创建管理端读写账号（缺省 admin_rw，dw / admin / meta 三库读写）。
# 全部账号名与口令只从项目根 .env 读取（由 compose env_file 注入容器环境），
# 账号名可经 DB_META_USER / DW_READONLY_USER / ADMIN_RW_USER 修改，不配则用缺省名。
# 已有数据卷的存量环境请改用 uv run python -m app.scripts.init_security_and_admin 幂等加固。
set -euo pipefail

META_USER="${DB_META_USER:-didilili}"
DW_RO_USER="${DW_READONLY_USER:-dw_readonly}"
ADMIN_USER="${ADMIN_RW_USER:-admin_rw}"

META_PW="${DB_META_PASSWORD:-}"
DW_RO_PW="${DW_READONLY_PASSWORD:-}"
ADMIN_PW="${ADMIN_RW_PASSWORD:-}"

if [ -z "${META_PW}" ] || [ -z "${DW_RO_PW}" ] || [ -z "${ADMIN_PW}" ]; then
  echo "z_admin_security.sh: 请在项目根 .env 中配置 DB_META_PASSWORD / DW_READONLY_PASSWORD / ADMIN_RW_PASSWORD" >&2
  exit 1
fi

# 账号名会被拼进下方 DDL，只允许字母数字与 _ -
for _u in "${META_USER}" "${DW_RO_USER}" "${ADMIN_USER}"; do
  if printf '%s' "${_u}" | grep -q '[^A-Za-z0-9_-]'; then
    echo "z_admin_security.sh: 账号名只能包含字母数字与 _ -（当前值不合法）" >&2
    exit 1
  fi
done

# 口令会被拼进下方 SQL heredoc：' 与 \ 会破坏 SQL 语法，$ 与 ` 会被 bash 展开，
# 双引号一并拒绝，保持与 .env 书写建议一致（推荐字母数字与 -_ 组合）。
# root 口令经容器环境传入、由官方入口消费，这里同样校验字符集，
# 防止 $ 等特殊字符被 compose 的 env_file 插值先行破坏后还能被当场发现
for _pw in "${META_PW}" "${DW_RO_PW}" "${ADMIN_PW}" "${MYSQL_ROOT_PASSWORD:-}"; do
  if printf '%s' "${_pw}" | grep -q "[\"'\\\\\$\`]"; then
    echo "z_admin_security.sh: 口令不能包含单引号、双引号、反斜杠、\$ 或反引号" >&2
    exit 1
  fi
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
    target_id      VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '目标业务主键，如 match_id 或 season_code',
    summary        VARCHAR(255) NOT NULL COMMENT '明中文操作摘要',
    before_json    JSON         NULL     COMMENT '变更前完整数据快照',
    after_json     JSON         NULL     COMMENT '变更后完整数据快照',
    ip_address     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '客户端 IP',
    created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
    INDEX idx_created_at (created_at DESC),
    INDEX idx_target (target_type, target_id),
    INDEX idx_action (action)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='管理端全链路操作审计表';

CREATE TABLE IF NOT EXISTS admin.player_alias_map (
    alias_name     VARCHAR(50)  PRIMARY KEY COMMENT '曾用名或小号昵称',
    canonical_name VARCHAR(50)  NOT NULL COMMENT '归一后的标准选手昵称',
    note           VARCHAR(255) NOT NULL DEFAULT '' COMMENT '备注说明',
    updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_canonical (canonical_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='选手全局曾用名映射表';

CREATE TABLE IF NOT EXISTS admin.ingest_staging_match (
    match_id        VARCHAR(32) PRIMARY KEY COMMENT '外部对局唯一键，如 2026-12-01T20-万象大赛',
    status          VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT '状态：pending=待审 / ignored=已忽略',
    season          VARCHAR(16) NOT NULL COMMENT '预判归属赛季编码',
    match_date      DATE        NOT NULL COMMENT '本地对局日期',
    slot_hour       TINYINT     NOT NULL COMMENT '本地对局整点 0-23',
    banned_faction  VARCHAR(20) NULL     COMMENT '禁用阵营',
    raw_seats_json  JSON        NOT NULL COMMENT '原始抓取与身份消歧标签明细（6 席位）',
    seats_json      JSON        NOT NULL COMMENT '当前待入库席位明细（含人工借号指认或映射结果）',
    has_warning     TINYINT     NOT NULL DEFAULT 0 COMMENT '是否含同名冲突/新棋手等需重点核对项',
    fetched_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_status_date (status, match_date DESC, slot_hour DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='外部采集对局待审暂存表';

-- meta 库账号：AI 问数链路的数据字典连接（应用配置 db_meta）
CREATE USER IF NOT EXISTS '${META_USER}'@'%' IDENTIFIED BY '${META_PW}';
ALTER USER '${META_USER}'@'%' IDENTIFIED BY '${META_PW}';
GRANT ALL PRIVILEGES ON meta.* TO '${META_USER}'@'%';

-- 前台只读账号：统计 / 预测 / 问数链路统一使用，物理只读
CREATE USER IF NOT EXISTS '${DW_RO_USER}'@'%' IDENTIFIED BY '${DW_RO_PW}';
ALTER USER '${DW_RO_USER}'@'%' IDENTIFIED BY '${DW_RO_PW}';
GRANT SELECT ON dw.dim_season        TO '${DW_RO_USER}'@'%';
GRANT SELECT ON dw.dim_faction       TO '${DW_RO_USER}'@'%';
GRANT SELECT ON dw.dim_lord          TO '${DW_RO_USER}'@'%';
GRANT SELECT ON dw.fact_match        TO '${DW_RO_USER}'@'%';
GRANT SELECT ON dw.fact_match_player TO '${DW_RO_USER}'@'%';

-- 管理端读写账号：管理维表/对局增删改、审计写入与数据导入
CREATE USER IF NOT EXISTS '${ADMIN_USER}'@'%' IDENTIFIED BY '${ADMIN_PW}';
ALTER USER '${ADMIN_USER}'@'%' IDENTIFIED BY '${ADMIN_PW}';
GRANT ALL PRIVILEGES ON dw.*    TO '${ADMIN_USER}'@'%';
GRANT ALL PRIVILEGES ON admin.* TO '${ADMIN_USER}'@'%';
GRANT ALL PRIVILEGES ON meta.*  TO '${ADMIN_USER}'@'%';

FLUSH PRIVILEGES;
SQL

echo "z_admin_security.sh: 三账号（${META_USER} / ${DW_RO_USER} / ${ADMIN_USER}）与审计库初始化完成"
