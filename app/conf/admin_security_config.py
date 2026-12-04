"""
管理端安全配置

集中安全读取 .env.admin 中的 ADMIN_* 环境变量。这些值不经过 OmegaConf、
也不注入任何 Docker 容器：Argon2id 口令哈希形如 $argon2id$v=19$... 含有 $
字符，新版 docker compose 会对 env_file 的值做 $ 变量插值，哈希会被错误
展开并触发大量告警，因此管理端登录配置与容器所需的数据库凭据（.env）分家，
只有后端进程经 python-dotenv（interpolate=False）读取。
"""

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from pwdlib import PasswordHash

# 项目根目录：app/conf/admin_security_config.py 往上两级
PROJECT_ROOT = Path(__file__).parents[2]

# 关闭插值加载：先 .env（数据库/LLM 凭据，app_config.yaml 的 oc.env 引用也在读），
# 再 .env.admin（管理端登录配置）。保证 Argon2id 哈希中的 $ 分段不被展开；
# load_dotenv 不会覆盖已存在的环境变量，重复调用是幂等的
load_dotenv(PROJECT_ROOT / ".env", interpolate=False)
load_dotenv(PROJECT_ROOT / ".env.admin", interpolate=False)

# 管理员口令校验统一走 Argon2id：pyproject 已固定 pwdlib[argon2]，
# recommended() 因此始终以 Argon2Hasher 作为首选哈希器
_admin_password_hasher = PasswordHash.recommended()


def hash_admin_password(password: str) -> str:
    """生成管理员口令的 Argon2id 哈希，供脚本与自测使用"""
    return _admin_password_hasher.hash(password)


def verify_admin_password(password: str, password_hash: str) -> bool:
    """恒定语义的口令校验：无论用户名是否匹配都执行同样昂贵的哈希计算"""
    try:
        return _admin_password_hasher.verify(password, password_hash)
    except Exception:
        # 哈希格式非法时返回 False，不向外抛异常
        return False


# 进程启动时预生成一个"哑哈希"：用户名不匹配的登录请求用它执行等价耗时的
# Argon2 校验，使错误用户名与错误密码的响应耗时一致，防管理员账号枚举
DUMMY_HASH: str = _admin_password_hasher.hash(secrets.token_urlsafe(32))

# 管理端会话令牌有效期（分钟）
SESSION_EXPIRE_MINUTES = 120

# JWT 密钥与口令哈希的最低安全要求
MIN_JWT_SECRET_LENGTH = 32


@dataclass
class AdminSecurityConfig:
    """从环境变量安全读取的管理端安全配置"""

    username: str
    password_hash: str
    jwt_secret: str
    cookie_secure: bool


def load_admin_security_config() -> AdminSecurityConfig | None:
    """
    读取并校验管理端安全配置。

    - 用户名、口令哈希、JWT 密钥全部就绪且格式合法时返回配置；
    - 否则返回 None：管理端整体 Fail-Closed，拒绝放行任何 /api/admin/* 请求。
    """
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password_hash = os.environ.get("ADMIN_PASSWORD_HASH", "").strip()
    jwt_secret = os.environ.get("ADMIN_JWT_SECRET", "").strip()
    cookie_secure = os.environ.get("ADMIN_COOKIE_SECURE", "").strip().lower() == "true"

    if not username or not password_hash.startswith("$argon2"):
        return None
    if len(jwt_secret) < MIN_JWT_SECRET_LENGTH:
        return None
    return AdminSecurityConfig(
        username=username,
        password_hash=password_hash,
        jwt_secret=jwt_secret,
        cookie_secure=cookie_secure,
    )
