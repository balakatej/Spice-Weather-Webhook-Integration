# Local transaction + weather integration starter

Requires Python 3.10+ only; no third-party dependencies.

1. `python app.py` from this directory. The default server is `http://127.0.0.1:8765`.
2. In another terminal: `python tests/smoke.py` (tests provided endpoints and fixture integrity).
3. Review `../reference/INTEGRATION_SPEC.md` and `fixtures/`.
4. Implement `integrate_transaction_event()` in `app.py` and split logic into modules if helpful.
5. Build/run a Postman collection from the supplied starter, then write a final `README.md` and technical PDF. Deadline: 27 November 2026.

Set environment variables via your shell if desired: `PORT`, `WEATHER_API_KEY`, `NOTIFY_WEBHOOK_TOKEN`, `UPSTREAM_TIMEOUT_SECONDS`. Example values in `.env.example` are empty; no live credentials are needed for local testing. The HTTP server reads OS environment, not `.env` automatically. Never commit a filled `.env`.

The local mock endpoints are available; `POST /webhook/transaction` currently returns 501 so the integration work remains to be completed. The `data/notification_outbox.jsonl` file will be created if a valid notification is received. Review the expected contract before testing the receiver. The supplied fixture collection is a starting point and must be expanded to demonstrate the completed flow and failures.
