"""Lightweight HMAC-SHA256 role tokens & NER pilot responder accounts."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Literal

from app.core.config import settings

RoleName = Literal["CITIZEN", "DISTRICT_OFFICER", "SDMA_ADMIN"]
ROLE_LEVEL: dict[RoleName, int] = {
    "CITIZEN": 1,
    "DISTRICT_OFFICER": 2,
    "SDMA_ADMIN": 3,
}


@dataclass(frozen=True)
class PilotUser:
    username: str
    full_name: str
    role: RoleName
    state: str
    district: str
    passcode: str


PILOT_USERS: dict[str, PilotUser] = {
    "citizen@ner.gov.in": PilotUser(
        username="citizen@ner.gov.in",
        full_name="Pan-NER Citizen Responder",
        role="CITIZEN",
        state="Pan-NER",
        district="All Districts",
        passcode="citizen123",
    ),
    "officer.sikkim@sdma.gov.in": PilotUser(
        username="officer.sikkim@sdma.gov.in",
        full_name="Tenzing Bhutia (District Disaster Officer)",
        role="DISTRICT_OFFICER",
        state="Sikkim",
        district="North Sikkim / Mangan",
        passcode="sikkim2026",
    ),
    "officer.meghalaya@sdma.gov.in": PilotUser(
        username="officer.meghalaya@sdma.gov.in",
        full_name="Bahunlang Lyngdoh (DDMA Officer)",
        role="DISTRICT_OFFICER",
        state="Meghalaya",
        district="East Khasi Hills",
        passcode="shillong2026",
    ),
    "admin.ner@ndma.gov.in": PilotUser(
        username="admin.ner@ndma.gov.in",
        full_name="Dr. R. Gogoi (NER Regional Command Admin)",
        role="SDMA_ADMIN",
        state="Pan-NER (8 States)",
        district="Regional HQ - Guwahati",
        passcode="neradmin2026",
    ),
}


def _secret_key() -> bytes:
    raw = settings.JWT_SECRET_KEY.get_secret_value() or "geoalert-ner-pilot-2026-secret-key"
    return raw.encode("utf-8")


def issue_role_token(user: PilotUser, ttl_seconds: int = 86400) -> str:
    payload = {
        "sub": user.username,
        "name": user.full_name,
        "role": user.role,
        "state": user.state,
        "district": user.district,
        "exp": int(time.time()) + ttl_seconds,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(_secret_key(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_role_token(token: str) -> dict[str, str | int] | None:
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(_secret_key(), body.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None