# GeoAlert NER: SMS Provider Changes Explained

What was changed in the code to make Twilio SMS work, why, and how to test it.

## Summary

The alert dispatcher (`POST /api/v1/alerts/dispatch`) previously had Twilio hard-wired inside
`app/services/alert_dispatcher.py`, reading raw environment variables. SMS sending was moved into a
small separate module with a provider switch (`SMS_PROVIDER`), and all SMS settings moved into the
central settings class. Provider choice is now configuration, not code.

The dispatch flow is unchanged:

```
1. Internet webhook (if configured)
2. SMS (the provider selected by SMS_PROVIDER)   <-- this part changed
3. USSD fallback string (always succeeds)
```

## Files changed

| File | Change |
|---|---|
| `app/services/sms.py` | **New.** `send_sms(phone, text)` returns the provider's message ID, raises `SmsError` on failure. Providers: `none`, `mock`, `twilio`. Twilio is called with `httpx` and HTTP Basic auth against Twilio's Messages REST endpoint |
| `app/services/alert_dispatcher.py` | Removed the inline Twilio code and its `os.getenv` reads. Tier 2 now calls `send_sms` when a provider is enabled. Attempt status reads e.g. `TWILIO_SENT (SM...)`, `MOCK_SENT (MOCK)`, or `FAILED (SmsError)` |
| `app/core/config.py` | New settings: `SMS_PROVIDER` (`none`/`mock`/`twilio`, default `none`), `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`. Per the project rules, `config.py` is the only place that reads environment variables |
| `.env.example` | Added `SMS_PROVIDER=mock` and the Twilio placeholders (no real secrets) |
| `tests/test_sms.py` | **New.** One test with mocked HTTP: checks the Twilio request URL and body, a Twilio error response, and a number without `+` being rejected. No real SMS is sent |

## Design notes

- **Provider switch.** Adding another provider later (for example MSG91) means one new function in
  `sms.py`, a few settings, and one branch in `send_sms`. The dispatcher does not change.
- **Failure behaviour.** Any SMS error is logged and recorded in the alert's `attempts` list, and the
  dispatcher falls through to the USSD fallback. An alert is never lost because SMS failed.
- **Default is safe.** With no `SMS_PROVIDER` set, no SMS is attempted.
- **Secrets.** Credentials live only in `.env` (gitignored). `.env.example` contains placeholders.
- **Fast2SMS.** An adapter for Fast2SMS was written and then removed. Its DLT route needs DLT
  registration and its quick route was too expensive (about ₹7 per SMS).

## Behaviour to know about

1. **Trial accounts accept only Twilio's canned template names as the message body.** Our real alert
   text is rejected until the Twilio account is upgraded.
2. **"Accepted" is not "delivered".** Twilio returns a message ID as soon as it accepts the request.
   For Indian numbers, a missing DLT registration can still cause carriers to drop the message.
   Check the Twilio message log for the final status.
3. **The alerts history file.** The dispatcher appends each alert, including the recipient phone
   number, to `data/alert_history.json`. Do not commit test entries containing real numbers.
4. **Node alerts service.** `services/alerts/` (Express + Twilio) was not changed and still has its
   own Twilio configuration.

## How it was verified

- Unit tests: `pytest tests/test_sms.py` passes. The full suite shows 46 passed, 4 failed. The 4
  failures are in `tests/test_weather_ingestion.py` and existed before these changes.
- Mock mode through the real endpoint: login as an officer, call `/alerts/dispatch`, got
  `SMS_GATEWAY` with `MOCK_SENT (MOCK)`, the alert text in the log, and a 401 without a token.
- Real Twilio send (trial): the API accepted two canned-template messages
  (`sms_appointment_reminders`, `sms_event_notifications`) to a verified Indian number and both
  arrived on the phone.
- Custom alert text over Twilio: not yet verified. It needs an upgraded account.

## Suggested next steps

1. Upgrade Twilio and test custom alert text to a verified number.
2. DLT registration (entity, sender header, templates in each language) for real delivery in India.
3. A recipients table with opt-in consent and a send-to-zone function, plus operator approval
   before public alerts, a cooldown per zone, and delivery-status callbacks.
4. Before any real deployment: remove `/auth/pilot-roster` (it lists demo passcodes) and the
   hardcoded default JWT secret.
