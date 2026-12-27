"""Explicit code login via the vendor, with per-device binding checks."""

import json
import os
import re
import tempfile
import time
from threading import Lock
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, SecretStr

from .application import Rejected
from .devices.cloud_jobs import CloudJobs


class Account(BaseModel):
    region: Literal["cn", "global"]
    account: SecretStr


class Login(Account):
    code: SecretStr


class Link:
    def __init__(self, root, printers, transport=None):
        self.path = root / "links.json"
        self.printers = printers
        self.lock = Lock()
        self.next_send = 0
        self.transport = transport
        self.links = json.loads(self.path.read_text()) if self.path.exists() else {}
        for key, settings in self.links.items():
            if key in printers:
                printers[key].port.use_cloud(CloudJobs(**settings))

    def update(self, key, settings):
        with self.lock:
            links = self.links.copy()
            if settings:
                links[key] = settings
            else:
                links.pop(key, None)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as temp:
                json.dump(links, temp)
            os.replace(temp.name, self.path)
            self.links = links
            self.printers[key].port.use_cloud(CloudJobs(**settings) if settings else None)
            return {"configured": bool(settings), "control_verified": False}

    def authenticate(self, key, body):
        account = body.account.get_secret_value().strip()
        sms = body.region == "cn" and re.fullmatch(r"1[0-9]{10}", account)
        if not sms and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
            raise Rejected("请输入邮箱或中国大陆手机号", 422)
        base = "https://api.bambulab.cn/v1/" if body.region == "cn" else "https://api.bambulab.com/v1/"
        step = "登录验证" if isinstance(body, Login) else ("短信验证码申请" if sms else "邮箱验证码申请")
        try:
            with httpx.Client(
                base_url=base,
                timeout=10,
                follow_redirects=False,
                trust_env=False,
                transport=self.transport,
            ) as c:
                if not isinstance(body, Login):
                    with self.lock:
                        if time.monotonic() < self.next_send:
                            raise Rejected("发送过于频繁，请稍后重试", 429)
                        self.next_send = time.monotonic() + 60
                    url = "user-service/user/sendsmscode" if sms else "user-service/user/sendemail/code"
                    r = c.post(
                        url, json={"phone" if sms else "email": account, "type": "codeLogin"}
                    ).raise_for_status()
                    result = r.json() if r.content else {}
                    if (
                        result.get("code", 0) not in (0, "0")
                        or result.get("error")
                        or result.get("success") is False
                    ):
                        raise Rejected(f"拓竹云未接受{step}，请核对账号和地区", 502)
                    return {"requested": True}
                code = body.code.get_secret_value().strip()
                if not re.fullmatch("[0-9]{4,10}", code):
                    raise Rejected("验证码格式不正确", 422)
                token = (
                    c.post("user-service/user/login", json={"account": account, "code": code})
                    .raise_for_status()
                    .json()
                    .get("accessToken")
                )
                if not token:
                    raise Rejected("登录未完成，可能需要额外验证", 403)
                c.headers["Authorization"] = "Bearer " + token
                step = "读取账号信息"
                uid = str(c.get("design-user-service/my/preference").raise_for_status().json()["uid"])
                step = "查询已绑定设备"
                devices = c.get("iot-service/api/user/bind").raise_for_status().json()["devices"]
                if not any(self.printers[key].port.matches_serial(d.get("dev_id")) for d in devices):
                    raise Rejected("当前账号没有绑定此打印机", 403)
                settings = dict(region=body.region, uid=uid, access_token=token)
                CloudJobs(**settings)
                return self.update(key, settings)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 429:
                raise Rejected(f"{step}过于频繁，请稍后重试（拓竹云 429）", 429) from None
            hint = "请核对账号、地区和验证码" if step == "登录验证" else "请核对账号和地区"
            if status == 403:
                hint = "拓竹云拒绝了请求，可能需要额外验证"
            elif status >= 500:
                hint = "拓竹云暂时不可用，请稍后重试"
            raise Rejected(f"{step}失败（拓竹云 {status}），{hint}", 502) from None
        except httpx.HTTPError:
            raise Rejected(f"{step}时连接拓竹云失败，请稍后重试", 502) from None
        except (ValueError, TypeError, KeyError, AttributeError):
            raise Rejected(f"{step}时拓竹云响应异常，绑定未更改", 502) from None


def routes(link, access):
    def guard(request: Request):
        access.admin(request)
        if request.url.scheme != "https":
            raise Rejected("请通过 HTTPS 登录后配置", 403)

    r = APIRouter(prefix="/api/cloud", dependencies=[Depends(guard)])

    @r.post("/code")
    def send(body: Account):
        return link.authenticate(None, body)

    @r.post("/{key}/link")
    def bind(key: str, body: Login):
        if key not in link.printers:
            raise Rejected("无此设备", 404)
        return link.authenticate(key, body)

    @r.delete("/{key}/link")
    def unlink(key: str):
        if key not in link.links:
            raise Rejected("不是通过网页绑定的设备", 409)
        return link.update(key, None)

    return r
