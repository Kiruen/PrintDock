"""Opaque session ids, short-lived in process. The static key is never a cookie."""

from collections import OrderedDict
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

COOKIE = "ld_session"


class Access:
    def __init__(self, admin: str, viewer: str):
        if min(len(admin), len(viewer)) < 32 or admin == viewer:
            raise ValueError("Two distinct strong keys are required")
        self.keys = {"admin": admin, "viewer": viewer}
        self.sessions = OrderedDict()
        self.lock = Lock()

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
