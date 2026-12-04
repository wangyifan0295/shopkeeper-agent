"""
存量 MySQL 环境一键安全加固脚本（幂等，可重复执行）

面向已经初始化过数据卷的 MySQL 容器，用 root 账号执行一次即可完成：
1. 创建管理端独立审计库 admin 与 admin_audit_log 审计表；
2. 创建最小权限只读账号（缺省 dw_readonly，仅 dw 库 5 张业务表的 SELECT）；
3. 创建管理端读写账号（缺省 admin_rw，dw / admin / meta 三库读写）；
4. 创建/同步 meta 库账号（缺省 didilili）并收敛其在 dw 库的残留 ALL 权限；
5. 顺带校验只读账号确实无法执行 DELETE，输出自检结论。
无需销毁现有对局数据卷。账号名与口令统一从 app_config（.env 的
DB_META_USER / DW_READONLY_USER / ADMIN_RW_USER 等变量）读取，
保证数据库账号与应用配置永远同源。

用法：
    uv run python -m app.scripts.init_security_and_admin
root 口令通过环境变量 INIT_MYSQL_ROOT_PASSWORD 提供，未提供时交互式隐藏输入。
"""

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from app.conf.app_config import app_config


def _esc(value: str) -> str:
    """转义口令里的特殊字符，避免拼进 DDL 时被误解析

    CREATE USER ... IDENTIFIED BY 不支持绑定参数，DDL 里的口令只能以
    转义后的字符串字面量嵌入；这里覆盖反斜杠与单引号两类破坏字符。
    连接串一律用 URL.create 组装，不经此函数。
    """
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _require_env_password(name: str) -> str:
    """从环境变量读取账号口令；缺失时给出明确指引并退出"""
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"缺少环境变量 {name}：请先在项目根 .env 中填写该账号口令")
        sys.exit(1)
    return value


def _require_root_password(cli_password: str | None = None) -> str:
    """读取 root 口令：命令行参数 > 环境变量 > 交互式隐藏输入"""
    if cli_password and cli_password.strip():
        return cli_password.strip()
    value = os.environ.get("INIT_MYSQL_ROOT_PASSWORD", "").strip()
    if value:
        return value
    print(
        "请输入 MySQL 容器当前的 root 口令（默认未改过则为 dili123，输入内容已隐藏）："
    )
    return getpass.getpass("root password: ")


# 与 docker/mysql/z_admin_security.sh 保持完全一致的审计表结构
AUDIT_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS admin.admin_audit_log (
    id             BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT '审计流水主键',
    request_id     VARCHAR(64)  NOT NULL COMMENT '关联请求追踪 ID',
    actor          VARCHAR(64)  NOT NULL COMMENT '操作管理员标识',
    action         VARCHAR(64)  NOT NULL COMMENT '动作编码，如 match.create / match.update / season.set_current',
    target_type    VARCHAR(32)  NOT NULL COMMENT '对象类型：auth / season / lord / faction / match / cache',
    target_id      VARCHAR(64)   NOT NULL DEFAULT '' COMMENT '目标业务主键，如 match_id 或 season_code',
    summary        VARCHAR(255) NOT NULL COMMENT '简明中文操作摘要',
    before_json    JSON         NULL     COMMENT '变更前完整数据快照',
    after_json    JSON         NULL     COMMENT '变更后完整数据快照',
    ip_address     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '客户端 IP',
    created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
    INDEX idx_created_at (created_at DESC),
    INDEX idx_target (target_type, target_id),
    INDEX idx_action (action)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='管理端全链路操作审计表'
"""

# 二期：选手全局曾用名映射表（全局小号/旧名 -> 标准入库名）
ALIAS_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS admin.player_alias_map (
    alias_name     VARCHAR(50)  PRIMARY KEY COMMENT '曾用名或小号昵称',
    canonical_name VARCHAR(50)  NOT NULL COMMENT '归一后的标准选手昵称',
    note           VARCHAR(255) NOT NULL DEFAULT '' COMMENT '备注说明',
    updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_canonical (canonical_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='选手全局曾用名映射表'
"""

# 二期：外部增量采集待审暂存表（支持跨会话分批核对与忽略废局）
STAGING_TABLE_DDL = """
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='外部采集对局待审暂存表'
"""


async def _grant_exists(conn, user: str, pattern: str) -> bool:
    """检查某账号是否已有匹配 SHOW GRANTS 输出的授权行"""
    rows = await conn.execute(text(f"SHOW GRANTS FOR {user}"))
    for row in rows.fetchall():
        if pattern in row[0]:
            return True
    return False


async def main(cli_root_password: str | None = None) -> None:
    dw_host = app_config.db_dw.host
    dw_port = app_config.db_dw.port
    # 账号名与口令同源：账号名来自 app_config（.env 可配，缺省 didilili 等现名）
    meta_user = app_config.db_meta.user
    dw_readonly_user = app_config.db_dw.user
    admin_rw_user = app_config.db_admin.user
    root_password = _require_root_password(cli_root_password)
    db_meta_password = _require_env_password("DB_META_PASSWORD")
    dw_readonly_password = _require_env_password("DW_READONLY_PASSWORD")
    admin_rw_password = _require_env_password("ADMIN_RW_PASSWORD")

    # root 连接不指定默认库，所有库名都用限定名写明
    # 用 URL.create 组装连接串：口令含 @ : / # 等特殊字符也不会被破坏
    engine = create_async_engine(
        URL.create(
            drivername="mysql+asyncmy",
            username="root",
            password=root_password,
            host=dw_host,
            port=dw_port,
            query={"charset": "utf8mb4"},
        )
    )

    try:
        async with engine.connect() as conn:
            # ---- 1) 管理端独立审计库与审计表（幂等） ----
            await conn.execute(
                text(
                    "CREATE DATABASE IF NOT EXISTS admin "
                    "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
                )
            )
            await conn.execute(text(AUDIT_TABLE_DDL))
            # 二期：曾用名映射与采集待审暂存表（幂等）
            await conn.execute(text(ALIAS_TABLE_DDL))
            await conn.execute(text(STAGING_TABLE_DDL))

            # ---- 2) 最小权限只读账号 dw_readonly ----
            await conn.execute(
                text(
                    f"CREATE USER IF NOT EXISTS '{dw_readonly_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(dw_readonly_password)}'"
                )
            )
            # 幂等更新口令：.env 改口令后重跑脚本即可生效
            await conn.execute(
                text(
                    f"ALTER USER '{dw_readonly_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(dw_readonly_password)}'"
                )
            )
            for table in (
                "dim_season",
                "dim_faction",
                "dim_lord",
                "fact_match",
                "fact_match_player",
            ):
                await conn.execute(
                    text(f"GRANT SELECT ON dw.{table} TO '{dw_readonly_user}'@'%'")
                )

            # ---- 3) 管理端读写账号 admin_rw ----
            await conn.execute(
                text(
                    f"CREATE USER IF NOT EXISTS '{admin_rw_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(admin_rw_password)}'"
                )
            )
            await conn.execute(
                text(
                    f"ALTER USER '{admin_rw_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(admin_rw_password)}'"
                )
            )
            for database in ("dw", "admin", "meta"):
                await conn.execute(
                    text(f"GRANT ALL PRIVILEGES ON {database}.* TO '{admin_rw_user}'@'%'")
                )

            # ---- 4) 创建/同步 meta 库账号并收敛其在 dw 库的残留权限 ----
            await conn.execute(
                text(
                    f"CREATE USER IF NOT EXISTS '{meta_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(db_meta_password)}'"
                )
            )
            await conn.execute(
                text(
                    f"ALTER USER '{meta_user}'@'%' "
                    f"IDENTIFIED BY '{_esc(db_meta_password)}'"
                )
            )
            await conn.execute(
                text(f"GRANT ALL PRIVILEGES ON meta.* TO '{meta_user}'@'%'")
            )
            if await _grant_exists(conn, f"'{meta_user}'@'%'", "ON `dw`.*"):
                await conn.execute(
                    text(f"REVOKE ALL PRIVILEGES ON dw.* FROM '{meta_user}'@'%'")
                )
                print(f"已收敛 {meta_user} 在 dw 库的全部权限（meta 库口令已同步）")

            await conn.execute(text("FLUSH PRIVILEGES"))
            await conn.commit()
    except OperationalError as exc:
        await engine.dispose()
        print(
            "\n[连接失败] MySQL 拒绝了 root 登录："
            f"{exc.orig}\n"
            "请确认：\n"
            "1. 修改 .env 并不会自动改变已运行容器的 root 密码，若未进数据库改过 root，默认仍为 dili123；\n"
            "2. 若你在数据库工具里改过 root 密码，可能只改了 'root'@'localhost' 而未改宿主机网桥对应的 'root'@'%'。"
        )
        sys.exit(1)

    await engine.dispose()

    # ---- 5) 自检：用 dw_readonly 连库验证只读物理隔离 ----
    readonly_engine = create_async_engine(
        URL.create(
            drivername="mysql+asyncmy",
            username=dw_readonly_user,
            password=dw_readonly_password,
            host=dw_host,
            port=dw_port,
            database="dw",
            query={"charset": "utf8mb4"},
        )
    )
    async with readonly_engine.connect() as conn:
        ok_select = (
            await conn.execute(text("select count(*) from dim_season"))
        ).scalar()
        print(f"自检：{dw_readonly_user} 可 SELECT dim_season（{ok_select} 行）")

        try:
            await conn.execute(text("delete from dim_season where 1=0"))
            print(f"自检失败：{dw_readonly_user} 竟然可以执行 DELETE！")
            sys.exit(1)
        except Exception:
            print(f"自检：{dw_readonly_user} 执行 DELETE 被数据库拒绝（符合预期）")

        try:
            await conn.execute(text("select count(*) from admin.admin_audit_log"))
            print(f"自检失败：{dw_readonly_user} 竟然可以访问 admin 库！")
            sys.exit(1)
        except Exception:
            print(f"自检：{dw_readonly_user} 访问 admin 库被数据库拒绝（符合预期）")
    await readonly_engine.dispose()

    print("init_security_and_admin：安全底座加固完成")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="存量 MySQL 环境一键安全加固")
    parser.add_argument("--root-password", help="可选：显式传入 MySQL root 口令")
    args = parser.parse_args()
    asyncio.run(main(args.root_password))
