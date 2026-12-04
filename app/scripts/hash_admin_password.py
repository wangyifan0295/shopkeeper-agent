"""
管理员口令哈希生成工具

交互式（隐藏输入）读取口令并输出 Argon2id 哈希串，
粘贴到项目根 .env.admin 的 ADMIN_PASSWORD_HASH 即可完成管理员口令配置，
代码仓与配置文件全程零明文口令。

用法：
    uv run python -m app.scripts.hash_admin_password
"""

import getpass
import sys

from app.conf.admin_security_config import hash_admin_password


def main() -> None:
    print("请输入管理员登录口令（输入内容已隐藏）：")
    password = getpass.getpass("password: ")
    if not password:
        print("口令不能为空")
        sys.exit(1)
    print("请再次输入以确认：")
    confirm = getpass.getpass("password again: ")
    if password != confirm:
        print("两次输入不一致")
        sys.exit(1)
    if len(password) < 8:
        print("口令长度至少 8 位，建议 12 位以上")
        sys.exit(1)

    print()
    print("生成的 Argon2id 哈希如下（整段复制）：")
    print()
    print(hash_admin_password(password))
    print()
    print("请粘贴到项目根 .env.admin 的 ADMIN_PASSWORD_HASH= 后面，然后重启服务生效。")


if __name__ == "__main__":
    main()
