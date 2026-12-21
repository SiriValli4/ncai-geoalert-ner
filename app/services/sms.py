"""SMS provider adapters. One async `send_sms` per provider; pick with SMS_PROVIDER.

Providers:
"none" (SMS tier skipped), "mock" (log only), "twilio". Add another provider (e.g. MSG91)
here later; the dispatcher doesn't change. Services must not import FastAPI.
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class SmsError(RuntimeError):
    """Provider rejected the message or is misconfigured."""


def sms_enabled() -> bool:
    return settings.SMS_PROVIDER != "none"


async def send_sms(phone: str, text: str) -> str:
    """Send one SMS and return the provider's message id. Raises SmsError on failure."""
    if settings.SMS_PROVIDER == "mock":
        logger.info("MOCK SMS to %s: %s", phone, text)
        return "MOCK"
    if settings.SMS_PROVIDER == "twilio":
        return await _twilio(phone, text)
    raise SmsError(f"SMS provider {settings.SMS_PROVIDER!r} is not enabled")


async def _twilio(phone: str, text: str) -> str:
    sid, token, sender = (
        settings.TWILIO_ACCOUNT_SID,
        settings.TWILIO_AUTH_TOKEN,
        settings.TWILIO_FROM_NUMBER,
    )
    if not (sid and token and sender):
        raise SmsError("TWILIO_ACCOUNT_SID / AUTH_TOKEN / FROM_NUMBER must all be set")
    if not phone.startswith("+"):
        raise SmsError("Twilio needs an E.164 number like +919XXXXXXXXX")
    async with httpx.AsyncClient(timeout=6.0) as client:
        resp = await client.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={"To": phone, "From": sender, "Body": text},
        )
    data = (
        resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    )
    # Twilio errors are JSON {"code", "message"}. 2xx = accepted, not delivered:
    # an unregistered DLT header/template can still be dropped by Indian carriers.
    if resp.status_code >= 300:
        raise SmsError(f"Twilio HTTP {resp.status_code}: {data.get('message', resp.text[:200])}")
    return str(data.get("sid", "SM_SENT"))
