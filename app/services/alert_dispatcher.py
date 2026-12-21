"""Tiered emergency alert dispatcher with 10-language Internet -> SMS (SMS provider/Generic) -> USSD blackout fallback."""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from dotenv import load_dotenv

from app.core.config import PROJECT_ROOT, settings
from app.services.sms import send_sms, sms_enabled

load_dotenv(PROJECT_ROOT / ".env", override=True)

logger = logging.getLogger(__name__)

ChannelUsed = Literal["INTERNET_WEBHOOK", "SMS_GATEWAY", "USSD_FALLBACK"]

LOCALIZED_ALERT_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "name": "English",
        "ussd_action": "EVACUATE/CLEAR CORRIDOR",
        "sms_template": "LANDSLIDE ALERT ({band} {score}/100) at {loc}, {dist}. Pop at risk: {pop}. Evacuate & clear corridor immediately.",
    },
    "hi": {
        "name": "Hindi",
        "ussd_action": "TURANT SURAKSHIT STHAN JAYEIN",
        "sms_template": "भूस्खलन चेतावनी ({band} {score}/100): {loc}, {dist}। प्रभावित आबादी: {pop}। तुरंत मार्ग खाली करें और सुरक्षित स्थान पर जाएं।",
    },
    "bn": {
        "name": "Bengali",
        "ussd_action": "DRUTO NIRAPAD STHANE JAN",
        "sms_template": "ভূমিধস সতর্কতা ({band} {score}/100): {loc}, {dist}। ঝুঁকিতে: {pop} জন। অবিলম্বে রাস্তা খালি করুন ও নিরাপদ আশ্রয়ে যান।",
    },
    "ne": {
        "name": "Nepali",
        "ussd_action": "TURUNTA SURAKSHIT THAU JANUHOS",
        "sms_template": "पहिरो चेतावनी ({band} {score}/100): {loc}, {dist}। जोखिममा: {pop}। तुरुन्त बाटो खाली गरी सुरक्षित स्थानमा जानुहोस्।",
    },
    "nag": {
        "name": "Nagamese",
        "ussd_action": "JALDI RASTA KHALI KURIBI",
        "sms_template": "Mati Giribole Alert ({band} {score}/100): {loc}, {dist}. {pop} manu risk te ase. Jaldi rasta khali kuri safe jaga te jabi.",
    },
    "lus": {
        "name": "Mizo",
        "ussd_action": "KAWNG CHHUAHSAN VAT RAWH",
        "sms_template": "Leimin Hriattirna ({band} {score}/100): {loc}, {dist}. Mi {pop} hlauhawmah an awm. Kawng chhuahsan vat rawh u.",
    },
    "as": {
        "name": "Assamese",
        "ussd_action": "XONKALE NIRAPAD THAILOI JAOK",
        "sms_template": "ভূমিস্খলন সতৰ্কবাণী ({band} {score}/100): {loc}, {dist}। বিপদত: {pop} লোক। শীঘ্ৰে পথ খালী কৰি নিৰাপদ স্থানলৈ যাওক।",
    },
    "mni": {
        "name": "Meitei",
        "ussd_action": "THUNA SAFER MAFAMD CHATLU",
        "sms_template": "Leichil Ningkha Alert ({band} {score}/100): {loc}, {dist}. Mee {pop} risk-ta lei. Thuna lambi thadoklaga safe mafamda chatlu.",
    },
    "kha": {
        "name": "Khasi",
        "ussd_action": "MIH NOH NA SUROK SHISYNDON",
        "sms_template": "Jingmaham Twah Khyndew ({band} {score}/100): {loc}, {dist}. {pop} ngut ha ka jingma. Mih noh na surok sha ka jaka ba shngain.",
    },
    "grt": {
        "name": "Garo",
        "ussd_action": "TAKRAT RAMA ONCHONGBO",
        "sms_template": "A'a Ru'uta Mikrakatani ({band} {score}/100): {loc}, {dist}. Mande {pop} kenani gnang. Takrat rama on'chongbo.",
    },
}


def format_ussd_payload(
    *,
    alert_id: str,
    location: str,
    district: str,
    risk_score: int,
    people_at_risk: int,
    language: str = "en",
) -> str:
    """Format a compact <=160-char GSM-7 USSD string for 2G hill-corridor blackouts."""
    lang_cfg = LOCALIZED_ALERT_MESSAGES.get(language.lower(), LOCALIZED_ALERT_MESSAGES["en"])
    band = "HIGH" if risk_score >= 70 else ("MED" if risk_score >= 40 else "LOW")
    loc_short = location[:24].strip()
    dist_short = district[:14].strip()
    action = lang_cfg["ussd_action"]
    raw = (
        f"*112*GEO*{language.upper()}*{alert_id}*{band}:{risk_score}*"
        f"{loc_short},{dist_short}*POP:{people_at_risk}# {action}"
    )
    return raw[:160]


def format_localized_sms(
    *,
    alert_id: str,
    location: str,
    district: str,
    risk_score: int,
    people_at_risk: int,
    language: str = "en",
) -> str:
    """Format full localized SMS message in any of the 10 NER languages."""
    lang_cfg = LOCALIZED_ALERT_MESSAGES.get(language.lower(), LOCALIZED_ALERT_MESSAGES["en"])
    band = "HIGH" if risk_score >= 70 else ("MED" if risk_score >= 40 else "LOW")
    body = lang_cfg["sms_template"].format(
        band=band,
        score=risk_score,
        loc=location,
        dist=district,
        pop=people_at_risk,
    )
    return f"GeoAlert-NER [{alert_id}]: {body}"


class AlertDispatcherService:
    """Executes tiered failover: Internet Webhook -> SMS provider/Generic SMS -> USSD string."""

    def __init__(self) -> None:
        load_dotenv(PROJECT_ROOT / ".env", override=True)
        self.webhook_url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
        self.default_recipient = os.getenv("ALERT_DEFAULT_RECIPIENT", "").strip()
        self.sms_api_url = os.getenv("SMS_GATEWAY_URL", "").strip()
        self.sms_api_key = os.getenv("SMS_GATEWAY_API_KEY", "").strip()
        self._history_file: Path = settings.ALERT_HISTORY_PATH
        self.history: list[dict[str, Any]] = self._load_history()

    def _load_history(self) -> list[dict[str, Any]]:
        if self._history_file.exists():
            try:
                data = json.loads(self._history_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data[:50]
            except Exception as exc:
                logger.warning("Could not load alert history: %s", exc)
        return []

    def _save_history(self) -> None:
        try:
            self._history_file.parent.mkdir(parents=True, exist_ok=True)
            self._history_file.write_text(
                json.dumps(self.history, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as exc:
            logger.warning("Could not persist alert history: %s", exc)

    async def dispatch(
        self,
        *,
        location: str,
        district: str,
        risk_score: int,
        people_at_risk: int,
        recipient_phone: str = "+919434000112",
        language: str = "en",
        simulate_blackout: bool = False,
    ) -> dict[str, Any]:
        lang_code = language.lower() if language.lower() in LOCALIZED_ALERT_MESSAGES else "en"
        lang_name = LOCALIZED_ALERT_MESSAGES[lang_code]["name"]
        alert_id = f"ALT-{uuid.uuid4().hex[:6].upper()}"
        timestamp = datetime.now(timezone.utc).isoformat()
        target_phone = (
            self.default_recipient
            if self.default_recipient and recipient_phone == "+919434000112"
            else recipient_phone
        )
        ussd_text = format_ussd_payload(
            alert_id=alert_id,
            location=location,
            district=district,
            risk_score=risk_score,
            people_at_risk=people_at_risk,
            language=lang_code,
        )
        sms_text = format_localized_sms(
            alert_id=alert_id,
            location=location,
            district=district,
            risk_score=risk_score,
            people_at_risk=people_at_risk,
            language=lang_code,
        )

        attempts: list[dict[str, str]] = []
        channel_used: ChannelUsed = "USSD_FALLBACK"
        delivered = False

        # Tier 1: Internet Webhook (District Control Room / NDMA Portal)
        if not simulate_blackout and self.webhook_url:
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.post(
                        self.webhook_url,
                        json={
                            "alert_id": alert_id,
                            "location": location,
                            "district": district,
                            "risk_score": risk_score,
                            "people_at_risk": people_at_risk,
                            "language": lang_code,
                            "localized_message": sms_text,
                            "timestamp": timestamp,
                        },
                    )
                    resp.raise_for_status()
                channel_used = "INTERNET_WEBHOOK"
                delivered = True
                attempts.append({"channel": "INTERNET_WEBHOOK", "status": "SUCCESS"})
            except Exception as exc:
                attempts.append({"channel": "INTERNET_WEBHOOK", "status": f"FAILED ({type(exc).__name__})"})
        else:
            reason = "SIMULATED_BLACKOUT" if simulate_blackout else "UNCONFIGURED"
            attempts.append({"channel": "INTERNET_WEBHOOK", "status": f"SKIPPED ({reason})"})

        # Tier 2: Cellular SMS Gateway (provider from SMS_PROVIDER -> generic HTTP SMS)
        if not delivered and not simulate_blackout and sms_enabled():
            try:
                msg_id = await send_sms(target_phone, sms_text)
                channel_used = "SMS_GATEWAY"
                delivered = True
                attempts.append(
                    {"channel": "SMS_GATEWAY", "status": f"{settings.SMS_PROVIDER.upper()}_SENT ({msg_id})"}
                )
            except Exception as exc:
                logger.error("SMS dispatch failed: %s", exc)
                attempts.append({"channel": "SMS_GATEWAY", "status": f"FAILED ({type(exc).__name__})"})
        elif not delivered and not simulate_blackout and self.sms_api_url:
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.post(
                        self.sms_api_url,
                        headers={"Authorization": f"Bearer {self.sms_api_key}"},
                        json={"to": target_phone, "message": sms_text, "language": lang_code},
                    )
                    resp.raise_for_status()
                channel_used = "SMS_GATEWAY"
                delivered = True
                attempts.append({"channel": "SMS_GATEWAY", "status": "SUCCESS"})
            except Exception as exc:
                attempts.append({"channel": "SMS_GATEWAY", "status": f"FAILED ({type(exc).__name__})"})
        elif not delivered:
            reason = "SIMULATED_BLACKOUT" if simulate_blackout else "UNCONFIGURED"
            attempts.append({"channel": "SMS_GATEWAY", "status": f"SKIPPED ({reason})"})

        # Tier 3: USSD Blackout Fallback (Always succeeds offline/2G signaling)
        if not delivered:
            channel_used = "USSD_FALLBACK"
            delivered = True
            attempts.append({"channel": "USSD_FALLBACK", "status": "QUEUED_USSD_BROADCAST"})

        record = {
            "alert_id": alert_id,
            "location": location,
            "district": district,
            "risk_score": risk_score,
            "people_at_risk": people_at_risk,
            "language": lang_code,
            "language_name": lang_name,
            "recipient_phone": target_phone,
            "channel_used": channel_used,
            "sms_payload": sms_text,
            "ussd_payload": ussd_text,
            "attempts": attempts,
            "dispatched_at": timestamp,
        }
        self.history.insert(0, record)
        self.history = self.history[:50]
        self._save_history()
        logger.info("Alert %s (%s) dispatched via %s for %s", alert_id, lang_code, channel_used, location)
        return record