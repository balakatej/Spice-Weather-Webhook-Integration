# Spice Software Studio India — Transaction Weather Webhook

A Python 3.10+ integration that validates transaction status-change events, verifies them against the supplied SQLite database, retrieves weather observations from the local REST fixture API, and forwards a privacy-safe notification to the local receiver.

> **Important:** The supplied weather endpoint is a deterministic local fixture service. It is not a live weather provider and does not represent live public weather conditions.

## Features

- Validates JSON object shape, required fields, event type, transaction ID, status and UTC timestamp.
- Reconciles event status with the trusted SQLite transaction row.
- Sends notifications only for successful transactions.
- Retrieves city and transaction details from SQLite, never from untrusted event fields.
- Builds the exact weather-enriched notification contract.
- Forwards JSON to `/mock/notify` and returns webhook HTTP 200 only after receiver HTTP 202 acceptance.
- Handles malformed/upstream JSON, non-2xx responses, timeouts and unavailable services.
- Prevents duplicate successful event IDs for the lifetime of the running process.
- Supports optional API-key and receiver-token authentication through environment variables.
- Avoids customer details, bank data, payment tokens, transaction amounts and credentials in outbound notifications and logs.

## Project structure

```text
.
├── app.py
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── Spice_Weather_Webhook_Final.postman_collection.json
├── Technical_Implementation_Report.pdf
├── COMPLETION_NOTE.txt
├── data/
│   └── transactions.sqlite3
├── fixtures/
│   ├── event_success.json
│   ├── event_failed.json
│   ├── event_pending.json
│   ├── event_bad_missing_fields.json
│   ├── expected_notification.json
│   └── weather_*.json
├── tests/
│   └── smoke.py
├── tests_acceptance.py
└── reference/
    ├── INTEGRATION_SPEC.md
    ├── POSTMAN_TEST_MATRIX.md
    ├── ACCEPTANCE_TEST_CASES.csv
    └── TECHNICAL_REPORT_OUTLINE.md
```

## Requirements

- Python 3.10 or later
- Postman (for manual API verification)
- No pip packages are required; the service uses Python standard-library modules.

Check Python:

```bash
python --version
```

## Run locally

Open a terminal in this project folder.

```bash
python app.py
```

The local service starts at `http://127.0.0.1:8765`.

Open a second terminal in the same folder and run the supplied smoke checks:

```bash
python tests/smoke.py
```

Expected output:

```text
PASS: starter mock endpoints, SQLite fixtures, JSON fixtures
```

## Environment configuration

The server reads environment variables from the operating system. It does **not** automatically load `.env`. `.env.example` documents the supported names; copy values into your shell or configure them in your deployment environment. Never commit a populated `.env`.

| Variable | Purpose | Default |
|---|---|---|
| `PORT` | Local server port | `8765` |
| `WEATHER_API_KEY` | Optional key sent as `X-API-Key` to weather endpoint | Unset |
| `NOTIFY_WEBHOOK_TOKEN` | Optional token sent as `X-Webhook-Token` to receiver | Unset |
| `UPSTREAM_TIMEOUT_SECONDS` | Timeout for weather and notification HTTP calls | `4` |
| `LOCAL_API_BASE_URL` | Optional base URL override for local fixture services | `http://127.0.0.1:<PORT>` |

Example PowerShell configuration:

```powershell
$env:PORT = "8765"
$env:UPSTREAM_TIMEOUT_SECONDS = "4"
$env:WEATHER_API_KEY = "your-local-weather-key"
$env:NOTIFY_WEBHOOK_TOKEN = "your-local-notification-token"
python app.py
```

When either optional credential is set, the matching local endpoint enforces it. Keep real values private and do not export them in Postman collections or source control.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Service health |
| GET | `/mock/weather?city=Hyderabad` | Local weather fixture |
| GET | `/transactions/TXN-1001` | Trusted transaction record |
| POST | `/mock/notify` | Simulated notification receiver |
| POST | `/webhook/transaction` | Completed transaction webhook |

### Incoming event example

```json
{
  "event_id": "evt-txn-1001-success",
  "type": "transaction.status_changed",
  "transaction_id": "TXN-1001",
  "status": "success",
  "occurred_at": "2026-11-20T10:30:00Z"
}
```

All fields are required. `occurred_at` must be a UTC ISO-8601 timestamp ending in `Z`. `transaction_id` must match `TXN-####`. The status must be `success`, `failed` or `pending`.

### Successful outgoing notification example

```json
{
  "event_id": "evt-txn-1001-success",
  "transaction_id": "TXN-1001",
  "status": "success",
  "city": "Hyderabad",
  "weather_summary": "Partly cloudy",
  "temperature_c": 29,
  "message": "Transaction TXN-1001 succeeded in Hyderabad. Weather: Partly cloudy, 29°C.",
  "occurred_at": "2026-11-20T10:30:00Z"
}
```

The city is taken from SQLite and weather data from the local weather REST endpoint. The event cannot supply its own city or amount. Customer names, bank details, payment tokens and transaction amounts are not forwarded.

## HTTP response behavior

| Situation | Webhook response |
|---|---|
| Successful forwarding; receiver accepted with 202 | `200`, `notified: true` |
| Failed or pending transaction matching SQLite | `200`, `notified: false` |
| Invalid JSON / missing / invalid event fields | `400` |
| Unknown transaction | `404` |
| Event status differs from SQLite | `409` |
| Weather/receiver invalid response or non-success | `502` |
| Weather/receiver timeout | `504` |
| Duplicate successful `event_id` | `200`, `notified: false`, `duplicate: true` |

The receiver's `202 Accepted` is the internal acknowledgement. The public webhook returns `200` only after that acknowledgement has been received and validated.

## Duplicate-event behavior and limitations

Duplicate successful `event_id` values are tracked in memory for the lifetime of the Python process. A duplicate received while the process is running does not create another outbox notification. The in-memory set resets when the service restarts. For production multi-worker or restart-safe guarantees, replace this with a persistent idempotency table and an atomic transaction/outbox pattern.

The supplied service is a local integration fixture, not a production deployment. The receiver writes accepted messages to `data/notification_outbox.jsonl`. The local server binds to `127.0.0.1`.

## Postman

Import `Spice_Weather_Webhook_Final.postman_collection.json` into Postman. The collection uses `{{base_url}}`, defaulting to `http://127.0.0.1:8765`.

Run the health, weather, transaction, success, failed, pending, malformed and mismatch requests. The collection includes assertions for the key HTTP outcomes. The complete 16-scenario acceptance suite, including simulated weather-provider and receiver failures, is run with:

```bash
python tests_acceptance.py
```

Expected summary:

```text
TEST SUMMARY: 18/18 passed (16 client acceptance + 2 supplemental timeout checks)
```

The failure-path checks use controlled in-process fault injection, so they do not require external credentials or an internet connection.

## Verification performed

- Starter smoke test: passed.
- Automated acceptance suite: 16 of 16 passed.
- Python syntax compilation: run with `python -m compileall -q .`.
- Manual Postman execution: not represented as completed by the automated test results; import and run the collection in Postman for a separate Postman execution record.

## Security notes

- No real credentials are included in this repository.
- Do not commit `.env`, tokens, or keys.
- Do not log request bodies or secrets.
- Outbound notification schema is allowlisted and excludes sensitive transaction data.
- Use HTTPS, durable idempotency, secret management, monitoring and an authenticated ingress in a production deployment.


## Publish to GitHub

Create an empty repository in your GitHub account, then run these commands from this project folder (replace the URL with your own repository URL):

```bash
git init
git add .
git commit -m "Complete transaction weather webhook integration"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
git push -u origin main
```

Check that `.env` and credentials are not included before pushing. The `.gitignore` excludes `.env` and the runtime notification outbox.

## Optional Pylint check

Pylint was not installed in the preparation environment. To run the client's requested Python lint check locally:

```bash
python -m pip install pylint
python -m pylint app.py tests_acceptance.py
```

Review and resolve any reported warnings before treating the lint step as complete.
