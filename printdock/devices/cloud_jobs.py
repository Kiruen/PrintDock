"""Optional, explicitly provisioned transport for an individual printer's job controls."""

import json
import re
import ssl
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

import paho.mqtt.client as mqtt

from .transport import DeviceError

HOSTS = {"cn": "cn.mqtt.bambulab.com", "global": "us.mqtt.bambulab.com"}


@dataclass(frozen=True)
class CloudJobs:
    region: str
    uid: str = field(repr=False)
    access_token: str = field(repr=False)

    def __post_init__(self):
        if (
            self.region not in HOSTS
            or not re.fullmatch(r"[0-9]{1,24}", self.uid)
            or not self.access_token
        ):
            raise ValueError("Invalid cloud job credentials")

    @contextmanager
    def session(self, serial):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
        client.tls_set_context(ssl.create_default_context())
        client.username_pw_set("u_" + self.uid, self.access_token)
        client.connect_timeout = 5
        result = []

        def connected(c, userdata, flags, reason, props):
            result.append(not reason.is_failure)

        client.on_connect = connected
        try:
            try:
                client.connect(HOSTS[self.region], 8883, keepalive=30)
                deadline = time.monotonic() + 6
                while not result and time.monotonic() < deadline:
                    if client.loop(timeout=0.25) != mqtt.MQTT_ERR_SUCCESS:
                        break
            except (OSError, ValueError, RuntimeError):
                raise DeviceError("云端连接失败，未发送打印指令") from None
            if result != [True]:
                raise DeviceError("云端登录未确认，请检查地区和授权有效期")

            def publish(group, command, seq, **args):
                light = (
                    group == "system"
                    and command == "ledctrl"
                    and args.get("led_node") == "chamber_light"
                )
                if not light and (
                    group != "print"
                    or command
                    not in (
                        "pause",
                        "resume",
                        "project_file",
                        "gcode_line",
                        "ams_change_filament",
                    )
                ):
                    raise DeviceError("不支持此云端操作")
                # No reconnect, retained commands or automatic retries. Only the LAN
                # status of the same task confirms a successful state transition.
                payload = json.dumps({group: {**args, "command": command, "sequence_id": seq}})
                try:
                    msg = client.publish(f"device/{serial}/request", payload, qos=0, retain=False)
                    msg.wait_for_publish(timeout=2)
                    return msg.is_published()
                except (OSError, ValueError, RuntimeError):
                    raise DeviceError("云端投递未确认，请检查设备状态") from None

            yield publish
        finally:
            client.disconnect()
