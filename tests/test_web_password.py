from hashlib import pbkdf2_hmac

import pytest
from fastapi import HTTPException

from printdock.security import Access


def test_password_is_web_only_and_rate_limited(monkeypatch):
    salt = b"0" * 16
    sample = "test-only"
    verifier = salt + pbkdf2_hmac("sha256", sample.encode(), salt, 600_000)
    auth = Access("a" * 40, "b" * 40, verifier.hex())
    assert auth.login(sample) == "admin"
    assert auth.bearer("Bearer " + sample) is None
    assert auth.bearer("Bearer " + "a" * 40) == "admin"
    assert auth.login("b" * 40) == "viewer"
    monkeypatch.setattr("printdock.security.monotonic", lambda: 1)
    for _ in range(5):
        assert auth.login("wrong") is None
    with pytest.raises(HTTPException) as exc:
        auth.login(sample)
    assert exc.value.status_code == 429
    monkeypatch.setattr("printdock.security.monotonic", lambda: 62)
    assert auth.login(sample) == "admin"
