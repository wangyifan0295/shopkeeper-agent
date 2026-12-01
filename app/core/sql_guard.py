"""
问数 SQL 只读防火墙

AI 生成的问数 SQL 在进入数据库执行前，必须先通过这里的 AST 级校验：
1. 语句数量必须严格等于 1，阻断分号拼接的多语句注入；
2. 语法树根节点必须是查询类型（SELECT / UNION），阻断增删改与运维语句；
3. 表名必须属于 5 张公开业务表白名单，且禁止携带任何跨库前缀。
配合 dw_readonly 只读账号，从应用层与数据库引擎层双重保证问数链路只读。
"""

import logging

import sqlglot
from sqlglot import exp

logger = logging.getLogger(__name__)

# 前台问数允许访问的全部表：与 dw_readonly 账号的授权范围保持一致
ALLOWED_TABLES: frozenset[str] = frozenset(
    {
        "dim_season",
        "dim_faction",
        "dim_lord",
        "fact_match",
        "fact_match_player",
    }
)

# 只读查询中禁止出现的拖时/锁行函数与子句（只读账号仍可执行，必须应用层拦截）
FORBIDDEN_FUNCTIONS: frozenset[str] = frozenset({"SLEEP", "BENCHMARK", "GET_LOCK"})


class UnsafeSQL(Exception):
    """SQL 未通过只读白名单校验时抛出，message 直接面向用户展示"""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def assert_safe_readonly_sql(sql: str) -> None:
    """校验一条问数 SQL：只允许单条 SELECT，且表必须在白名单内"""

    try:
        statements = sqlglot.parse(sql, read="mysql")
    except sqlglot.errors.ParseError as exc:
        raise UnsafeSQL(f"SQL 解析失败，无法确认其安全性：{exc}") from exc

    # 过滤掉纯空语句（如单独一个分号），剩下的必须恰好一条
    statements = [stmt for stmt in statements if stmt is not None]
    if len(statements) != 1:
        raise UnsafeSQL("只允许执行单条查询语句，禁止多语句执行")
    statement = statements[0]

    # 根节点必须是查询类型：INSERT / UPDATE / DELETE / DROP / SHOW / SET 等一律拒绝
    if not isinstance(statement, (exp.Select, exp.Union)):
        kind = statement.key.upper() if statement.key else "未知类型"
        raise UnsafeSQL(f"只允许只读查询（SELECT），拦截到非查询语句：{kind}")

    # SELECT ... INTO OUTFILE / DUMPFILE 属于带副作用的导出子句，必须拦截
    if statement.find(exp.Into) is not None:
        raise UnsafeSQL("禁止使用 INTO OUTFILE / INTO DUMPFILE 子句")

    # FOR UPDATE / FOR SHARE 会锁定行阻塞管理端写入，只读链路一律拒绝
    if statement.find(exp.Lock) is not None:
        raise UnsafeSQL("只读查询禁止使用 FOR UPDATE / FOR SHARE 锁定子句")

    # SLEEP / BENCHMARK 等拖时函数可被用来占满连接池，必须拦截
    # 注：sqlglot 对未知函数解析为 Anonymous，真实函数名在 name 属性里
    for func in statement.find_all(exp.Func):
        func_name = str(func.name or func.sql_name() or "").upper()
        if func_name in FORBIDDEN_FUNCTIONS:
            raise UnsafeSQL(f"禁止在问数 SQL 中使用 {func_name} 函数")

    # 收集 CTE 别名：白名单校验时应忽略 with 子句里定义的临时表名
    cte_names = {cte.alias_or_name for cte in statement.find_all(exp.CTE)}

    for table in statement.find_all(exp.Table):
        table_name = table.name
        # CTE 引用不是物理表，跳过；但带库前缀的 CTE 引用同样不允许
        if table_name in cte_names and table.db == "":
            continue
        if table.db != "":
            raise UnsafeSQL(f"禁止访问跨库表：{table.db}.{table_name}")
        if table_name not in ALLOWED_TABLES:
            raise UnsafeSQL(f"表 {table_name} 不在允许访问的白名单内")


if __name__ == "__main__":
    # 简单自测：合法查询通过，各典型攻击面被拦截
    good_cases = [
        "select count(*) from fact_match",
        "SELECT * FROM dim_lord WHERE lord_name = '阿离'",
        "with base as (select * from fact_match) select count(*) from base",
    ]
    bad_cases = [
        "select 1; delete from fact_match",
        "update fact_match set season = 'S9'",
        "insert into fact_match values (1, 2, 3)",
        "delete from fact_match_player",
        "select * from mysql.user",
        "select * from information_schema.tables",
        "select * from other_db.fact_match",
        "select * from fact_match into outfile '/tmp/x'",
        "show tables",
        "set @a = 1",
        "drop table fact_match",
        "alter table fact_match add column x int",
        "select * from nonexistent_table",
        "select * from fact_match where 1=0 for update",
        "select sleep(10)",
        "select benchmark(99999999, md5('x'))",
    ]
    for sql in good_cases:
        assert_safe_readonly_sql(sql)
    for sql in bad_cases:
        try:
            assert_safe_readonly_sql(sql)
        except UnsafeSQL:
            continue
        raise AssertionError(f"应当被拦截的 SQL 通过了校验：{sql}")
    print("sql_guard 自测全部通过")
