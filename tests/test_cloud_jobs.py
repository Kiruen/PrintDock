import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from printdock.devices.cloud_jobs import CloudJobs, DeviceError


@pytest.mark.parametrize(
    "region,host", [("global", "us.mqtt.bambulab.com"), ("cn", "cn.mqtt.bambulab.com")]
)
@pytest.mark.parametrize("action", ["pause", "resume"])
def test_cloud_transport(monkeypatch, region, host, action):
    c = Mock()
    monkeypatch.setattr("printdock.devices.cloud_jobs.mqtt.Client", lambda *a, **k: c)
    c.loop.side_effect = lambda **kw: (
        c.on_connect(c, None, None, SimpleNamespace(is_failure=False), None) or 0
    )
    c.publish.return_value.is_published.return_value = True
    auth = CloudJobs(region, "123", "example-session")
    assert "example-session" not in repr(auth)
    with auth.session("test") as send:
        assert send("print", action, "1234")
        with pytest.raises(DeviceError):
            send("print", "stop", "5678")
    c.connect.assert_called_once_with(host, 8883, keepalive=30)
    c.username_pw_set.assert_called_once_with("u_123", "example-session")
    c.publish.assert_called_once()
    assert json.loads(c.publish.call_args.args[1]) == {
        "print": {"command": action, "sequence_id": "1234"}
    }
    assert c.publish.call_args.kwargs == {"qos": 0, "retain": False}
    c.disconnect.assert_called_once()


def test_no_commands_sent_after_auth_failure(monkeypatch):
    c = Mock()
    monkeypatch.setattr("printdock.devices.cloud_jobs.mqtt.Client", lambda *a, **k: c)
    c.loop.side_effect = lambda **kw: (
        c.on_connect(c, None, None, SimpleNamespace(is_failure=True), None) or 0
    )
    with pytest.raises(DeviceError):
        with CloudJobs("cn", "111", "example-session").session("test"):
            pytest.fail("must not allow writes")
    c.publish.assert_not_called()


def test_credentials_are_bound_to_known_brokers():
    with pytest.raises(ValueError):
        CloudJobs("custom", "111", "example-session")
