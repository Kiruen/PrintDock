"""Opaque session ids, short-lived in process. The static key is never a cookie."""

from collections import OrderedDict, deque
from hashlib import pbkdf2_hmac
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

COOKIE = "ld_session"


class Access:
    def __init__(self, admin: str, viewer: str, web_password: str | None = None):
        if min(len(admin), len(viewer)) < 32 or admin == viewer:
            raise ValueError("Two distinct strong keys are required")
        self.keys = {"admin": admin, "viewer": viewer}
        self.sessions = OrderedDict()
        self.lock = Lock()
        self.failures = deque()
        self.password_lock = Lock()
        self.web_password = bytes.fromhex(web_password) if web_password is not None else None
        if self.web_password is not None and len(self.web_password) != 48:
            raise ValueError("Invalid web password configuration")

    def login(self, value: str):
        role = self.verify(value)
        if self.web_password is None or role == "viewer":
            return role
        # One admin account behind trusted proxies; never trust client-supplied IPs.
        with self.password_lock:
            now = monotonic()
            while self.failures and self.failures[0] <= now - 60:
                self.failures.popleft()
            if len(self.failures) >= 5:
                raise HTTPException(429, "登录尝试过多，请稍后再试")
            digest = pbkdf2_hmac("sha256", value.encode(), self.web_password[:16], 600_000)
            if compare_digest(digest, self.web_password[16:]):
                self.failures.clear()
                return "admin"
            self.failures.append(now)
            return None

    def verify(self, value):
        for role, key in self.keys.items():
            if compare_digest(key.encode(), value.encode()):
                return role
        return None

    def create(self, role):
        sid = token_urlsafe(32)
        with self.lock:
            if len(self.sessions) >= 256:
                self.sessions.popitem(last=False)
            self.sessions[sid] = (role, monotonic() + 86400 * 7)
        return sid

    def revoke(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)

    def role(self, request: Request):
        if "authorization" in request.headers:
            return self.bearer(request.headers["authorization"])
        with self.lock:
            role, expires = self.sessions.get(request.cookies.get(COOKIE), (None, 0))
        return role if expires > monotonic() else None

    def bearer(self, header):
        scheme, _, value = header.partition(" ")
        if scheme.lower() == "bearer":
            return self.verify(value)

    def logged_in(self, request: Request):
        role = self.role(request)
        if role is None:
            raise HTTPException(401, "请先登录")
        return role

    def admin(self, request: Request):
        if self.logged_in(request) != "admin":
            raise HTTPException(403, "需要管理员权限")
