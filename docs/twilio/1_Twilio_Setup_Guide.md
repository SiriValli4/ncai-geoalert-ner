# GeoAlert NER: Twilio SMS Setup Guide

How to create a Twilio account, get the keys, and connect them to GeoAlert NER so the
alert dispatcher can send SMS.

> **Never email, commit or paste your Auth Token.** It goes only in your local `.env`
> file, which is gitignored.

---

## 1. Create a Twilio account

1. Go to https://www.twilio.com/try-twilio and sign up with your email.
2. Verify your email address, then verify your own mobile number (Twilio texts you a code).
3. On the onboarding questions, choose:
   - **What are you looking to build?** Messaging
   - **How would you like to build?** With code
   - **Building for a nonprofit or government?** Tick this **only** if it is true. If this is a
     personal, college or hackathon project, leave it unticked.
   - You can also click **Skip**; the answers only tailor the screens you see.

## 2. Get the three values the app needs

All three are on the **Account Dashboard** of the Twilio Console (https://console.twilio.com).

| Value | Where to find it | Looks like |
|---|---|---|
| **Account SID** | Dashboard, "Account Info" | `AC` followed by 32 characters |
| **Auth Token** | Dashboard, "Account Info" (click the eye icon to reveal) | 32 characters |
| **Twilio phone number** (the "from" number) | Dashboard, "Get phone number" button; or Phone Numbers → Manage → Active numbers | `+1XXXXXXXXXX` |

Getting the number: click **Get phone number**. On a trial account Twilio assigns a US number
paid for from your trial credit. It must be SMS-capable (the number list shows capability icons).
If you don't see the button, use Phone Numbers → Manage → Buy a number.

## 3. Trial account restrictions you will hit

- **Verified recipients only.** A trial account can only text numbers you have verified under
  Phone Numbers → Verified Caller IDs. To text another person, add their number there; they enter
  a code Twilio sends.
- **Predefined templates only.** On the current trial, the message body must be the *name* of one
  of Twilio's canned templates (for example `sms_appointment_reminders` or
  `sms_event_notifications`). Custom text, such as our landslide alert, is rejected with:
  `Invalid template name. Trial accounts can only use predefined SMS templates.`
  Upgrading the account (console button "Upgrade for full access", needs a payment method) removes
  this restriction.
- **Geo permissions.** Enable India under Messaging → Settings → Geo permissions, otherwise sends
  to Indian numbers fail.
- **India delivery and DLT.** India requires DLT registration (entity, sender header, message
  templates) on an operator portal for commercial/alert SMS. Without it, carriers may drop messages
  even when Twilio reports them as "sent". Always check the final status in
  Monitor → Logs → Messaging in the Twilio console. Test results to your own verified number
  can differ from delivery to residents.

## 4. Put the values in `.env`

In the project root, copy the example file if you haven't already:

```bash
cp .env.example .env
```

Edit `.env` and set these four lines (no quotes, no spaces around `=`):

```
SMS_PROVIDER=twilio
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your_auth_token
TWILIO_FROM_NUMBER=+1XXXXXXXXXX
```

`SMS_PROVIDER` accepts:

| Value | Behaviour |
|---|---|
| `none` (default if unset) | SMS step skipped; the dispatcher falls back to USSD |
| `mock` | Logs the message instead of sending it. Free; use for development |
| `twilio` | Sends a real SMS through Twilio |

**Important:** if `SMS_PROVIDER` is missing from `.env`, the app treats it as `none` and silently
skips SMS even when the Twilio keys are present.

## 5. Run the app and check it works

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[risk,dev]"
pip install "scikit-learn==1.9.1"      # the saved risk model needs this version
docker compose up -d db && alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Restart uvicorn every time you change `.env`; settings are read at startup.

### Check A: automated tests (no network, no cost)

```bash
pytest tests/test_sms.py -v
```

### Check B: full flow in mock mode (no SMS sent)

1. Set `SMS_PROVIDER=mock` and restart.
2. Open http://localhost:8000/docs.
3. `POST /api/v1/auth/login` with a demo officer account from `PILOT_USERS` in
   `app/core/security.py`. Copy the `access_token`, click **Authorize**, paste it.
4. `POST /api/v1/alerts/dispatch` with, for example:
   ```json
   {"location": "Test", "district": "Test", "risk_score": 75,
    "recipient_phone": "+91XXXXXXXXXX"}
   ```
5. Expected: `channel_used: SMS_GATEWAY`, attempt status `MOCK_SENT (MOCK)`, and a
   `MOCK SMS to ...` line in the server log.

### Check C: real send (trial account)

Because of the template restriction, test the Twilio link directly with a canned template name:

```bash
python -c "
import asyncio
from app.services.sms import send_sms
print(asyncio.run(send_sms('+91XXXXXXXXXX', 'sms_event_notifications')))"
```

It prints a message ID starting with `SM`. The recipient must be a verified number. Then confirm
delivery in Monitor → Logs → Messaging.

### Check D: real alert text (after upgrading Twilio)

Set `SMS_PROVIDER=twilio`, restart, and repeat the `/alerts/dispatch` call from Check B. Expect
attempt status `TWILIO_SENT (SM...)`, and the alert text on your phone.

## 6. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Dispatch shows `SKIPPED (UNCONFIGURED)` for SMS | `SMS_PROVIDER` is missing or `none`; set it and restart |
| `FAILED (SmsError)`, log says `Invalid template name` | Trial restriction; use a canned template name or upgrade |
| `FAILED (SmsError)`, log says `must all be set` | One of the three `TWILIO_*` values is empty |
| `Twilio needs an E.164 number` | Recipient must start with `+` and country code, e.g. `+91...` |
| Twilio says "sent" but phone gets nothing | Check Monitor → Logs → Messaging for the carrier error; likely India DLT or geo permissions |
| 401 from `/alerts/dispatch` | Log in first and authorize with the officer token |
