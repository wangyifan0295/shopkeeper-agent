"""
管理端单管理员认证服务

集中实现管理端登录的全部安全机制：
1. Argon2id 口令校验 + 用户名恒定时间比对：无论用户名是否正确都执行等价耗时的
   哈希校验（用户名不匹配时校验预生成的 DUMMY_HASH），使错误用户名与错误密码
   的响应耗时一致，防管理员账号枚举；
2. 按 IP 的连续失败冷却锁：15 分钟窗口内密码错满 5 次锁定 15 分钟，锁定期内
   直接拒绝，不消耗 Argon2 CPU 算力，防哈希 DoS；
3. 短效 PyJWT 会话令牌（含进程内 session_epoch 代次）+ 32 字节随机 CSRF 令牌：
   logout 自增 epoch 使此前签发的全部令牌立即失效，实现一键即时登出。
"""

import secrets
import time
from collections import deque
from dataclasses import dataclass

import jwt

from app.conf.admin_security_config import DUMMY_HASH as _DUMMY_HASH
from app.conf.admin_security_config import (
    SESSION_EXPIRE_MINUTES,
    load_admin_security_config,
    verify_admin_password,
)

# 防爆破参数：15 分钟窗口内连续失败 5 次锁定 15 分钟
LOCK_WINDOW_SECONDS = 15 * 60
LOCK_THRESHOLD = 5

# 会话 Cookie 名：Path 限定在 /api/admin 下，前端脚本不可读（HttpOnly）
SESSION_COOKIE_NAME = "admin_session"


class AdminAuthError(Exception):
    """认证失败：message 直接作为 401/423 响应提示"""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class AdminSession:
    """一次成功登录产出的会话上下文"""

    token: str
    csrf_token: str
    expire_at: int
    username: str


class AdminAuthService:
    """无状态校验 + 进程内存锁的管理端认证服务（单管理员单进程场景）"""

    def __init__(self) -> None:
        self._failed_logins: dict[str, deque[float]] = {}
        # 满 5 次失败时刻起的绝对锁定截止时间（monotonic 秒），实现方案约定的
        # 「锁定 15 分钟」固定时长语义，而非随滑动窗口缩短
        self._locked_until: dict[str, float] = {}
        self._session_epoch: int = 0

    # ---------- 配置 ----------

    @property
    def enabled(self) -> bool:
        """管理端是否已配置就绪：未就绪时全部 /api/admin/* Fail-Closed 拒绝服务"""
        return load_admin_security_config() is not None

    @property
    def cookie_secure(self) -> bool:
        """生产环境（HTTPS）下为会话 Cookie 追加 Secure 属性"""
        config = load_admin_security_config()
        return bool(config and config.cookie_secure)

    # ---------- 防爆破锁 ----------

    def _check_locked(self, ip: str) -> int:
        """返回该 IP 剩余锁定秒数，0 表示未锁定"""
        locked_until = self._locked_until.get(ip, 0.0)
        if locked_until > time.monotonic():
            return int(locked_until - time.monotonic())
        # 锁定期已过：清掉锁标记与窗口外的失败记录，重新计数
        self._locked_until.pop(ip, None)
        failures = self._failed_logins.get(ip)
        if failures:
            while failures and failures[0] <= time.monotonic() - LOCK_WINDOW_SECONDS:
                failures.popleft()
        return 0

    def _record_failure(self, ip: str) -> None:
        failures = self._failed_logins.setdefault(ip, deque())
        failures.append(time.monotonic())
        # 丢弃已滑出 15 分钟窗口的旧失败记录
        while failures and failures[0] <= time.monotonic() - LOCK_WINDOW_SECONDS:
            failures.popleft()
        if len(failures) >= LOCK_THRESHOLD:
            # 从触发锁定的这一刻起固定锁定 15 分钟
            self._locked_until[ip] = time.monotonic() + LOCK_WINDOW_SECONDS

    def _clear_failures(self, ip: str) -> None:
        self._failed_logins.pop(ip, None)
        self._locked_until.pop(ip, None)

    # ---------- 登录 / 登出 / 校验 ----------

    def login(self, username: str, password: str, ip: str) -> AdminSession:
        """校验口令并签发短效会话令牌；被锁定或凭证错误时抛 AdminAuthError"""

        config = load_admin_security_config()
        if config is None:
            raise AdminAuthError("管理端未启用", status_code=503)

        locked_seconds = self._check_locked(ip)
        if locked_seconds > 0:
            # 锁定期内不执行 Argon2 校验，防哈希 DoS 攻击
            raise AdminAuthError(
                f"失败次数过多，已锁定，请 {locked_seconds // 60} 分钟后再试",
                status_code=423,
            )

        # 用户名先做恒定时间比对，但无论结果如何都执行一次等价耗时的 Argon2
        # 校验，使响应耗时与具体失败原因无关
        username_match = secrets.compare_digest(
            username.encode("utf-8"), config.username.encode("utf-8")
        )
        hash_to_verify = config.password_hash if username_match else _DUMMY_HASH
        password_ok = verify_admin_password(password, hash_to_verify)

        if not (username_match and password_ok):
            self._record_failure(ip)
            raise AdminAuthError("用户名或口令错误")

        # 成功登录立即清零该 IP 的失败计数
        self._clear_failures(ip)

        csrf_token = secrets.token_hex(32)
        now = int(time.time())
        expire_at = now + SESSION_EXPIRE_MINUTES * 60
        payload = {
            "sub": config.username,
            "iat": now,
            "exp": expire_at,
            "epoch": self._session_epoch,
            "csrf": csrf_token,
        }
        token = jwt.encode(payload, config.jwt_secret, algorithm="HS256")
        return AdminSession(
            token=token,
            csrf_token=csrf_token,
            expire_at=expire_at,
            username=config.username,
        )

    def verify_token(self, token: str) -> dict:
        """校验会话令牌：签名、有效期、epoch 代次全部通过才放行"""

        config = load_admin_security_config()
        if config is None:
            raise AdminAuthError("管理端未启用", status_code=503)
        try:
            payload = jwt.decode(
                token,
                config.jwt_secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AdminAuthError("会话已过期，请重新登录") from exc
        except jwt.InvalidTokenError as exc:
            raise AdminAuthError("无效的会话令牌") from exc

        if int(payload.get("epoch", -1)) != self._session_epoch:
            raise AdminAuthError("会话已失效，请重新登录")
        if str(payload.get("sub", "")) != config.username:
            raise AdminAuthError("无效的会话令牌")
        return payload

    def verify_csrf(self, payload: dict, header_token: str) -> None:
        """非安全方法请求头 X-CSRF-Token 必须与令牌内摘要一致"""
        expected = str(payload.get("csrf", ""))
        if not header_token or not secrets.compare_digest(
            header_token.encode("utf-8"), expected.encode("utf-8")
        ):
            raise AdminAuthError("CSRF 校验失败", status_code=403)

    def logout(self) -> None:
        """自增进程内会话代次：此前签发的所有令牌立即全部失效"""
        self._session_epoch += 1


# 应用内单例：登录失败计数与代次计数都必须进程内共享
admin_auth_service = AdminAuthService()


def _self_test() -> None:
    """离线自测防爆破锁固定时长语义（不依赖数据库）"""
    service = AdminAuthService()
    # 窗口外的 5 次失败不构成锁定
    service._failed_logins["1.2.3.4"] = deque(
        [time.monotonic() - LOCK_WINDOW_SECONDS - 1] * LOCK_THRESHOLD
    )
    assert service._check_locked("1.2.3.4") == 0, "窗口外失败不应锁定"
    # 通过 _record_failure 触发锁定：自触发时刻起固定锁定 15 分钟
    for _ in range(LOCK_THRESHOLD):
        service._record_failure("1.2.3.4")
    remaining = service._check_locked("1.2.3.4")
    assert LOCK_WINDOW_SECONDS - 3 <= remaining <= LOCK_WINDOW_SECONDS, (
        "锁定应从触发时刻起持续约 15 分钟"
    )
    assert service._check_locked("5.6.7.8") == 0, "其他 IP 不受影响"
    # 成功登录清零失败与锁定
    service._clear_failures("1.2.3.4")
    assert service._check_locked("1.2.3.4") == 0, "成功登录后应立即解锁"
    # epoch 失效逻辑
    payload = {"epoch": service._session_epoch, "sub": "x", "csrf": "y"}
    assert payload["epoch"] == service._session_epoch
    service.logout()
    assert payload["epoch"] != service._session_epoch, "logout 后旧代次令牌应失效"
    print("admin_auth_service 自测通过")


if __name__ == "__main__":
    _self_test()
