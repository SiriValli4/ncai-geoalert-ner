from __future__ import annotations

import httpx
import pytest

from app.core.config import settings
from app.services import sms


async def test_twilio_request_and_error(monkeypatch):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(req.url), req.read()
        if b"To=%2B1" in seen["body"]:
            return httpx.Response(400, json={"code": 21608, "message": "unverified"})
        return httpx.Response(201, json={"sid": "SMxyz"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        sms.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler))
    )
    for k, v in dict(
        SMS_PROVIDER="twilio",
        TWILIO_ACCOUNT_SID="AC1",
        TWILIO_AUTH_TOKEN="t",
        TWILIO_FROM_NUMBER="+15550001111",
    ).items():
        monkeypatch.setattr(settings, k, v)
    assert await sms.send_sms("+919434000112", "hi") == "SMxyz"
    assert "Accounts/AC1/Messages.json" in seen["url"]
    with pytest.raises(sms.SmsError, match="unverified"):
        await sms.send_sms("+14155550123", "hi")
    with pytest.raises(sms.SmsError):
        await sms.send_sms("9434000112", "hi")
