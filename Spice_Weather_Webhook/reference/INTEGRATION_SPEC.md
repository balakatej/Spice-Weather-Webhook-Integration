# Transaction status + weather notification integration

## Working scenario
The local weather endpoint supplies stable weather observations for reproducible tests. It does not certify live public weather conditions. The freelancer may document optional external-provider considerations, but live API credentials are not required.
Spice Software Studio India is building an operations-alert workflow for successful service transactions. The integration enriches each qualifying transaction event with a weather observation from the supplied local REST provider for its delivery city, then sends a formatted JSON notification to an operations communication endpoint. Use the included local weather provider and notification receiver as the integration targets. The integration must not transmit customer names, bank details or payment tokens.

## Source systems, supplied in the ZIP
- `starter/data/transactions.sqlite3`: SQLite transaction table with 12 records; the `city` field is a weather lookup key.
- `starter/fixtures/weather_*.json`: city-scoped weather API response examples. Local server provides `GET /mock/weather?city=...`, with optional `X-API-Key` header matching `WEATHER_API_KEY` in environment (a local test key is optional).
- `POST /webhook/transaction`: endpoint **to be implemented**. Receives the transaction event JSON (see fixture). Only events with `status=success` should produce a notification; other statuses should be acknowledged without notifications.
- `POST /mock/notify`: simulated communication channel; expects `X-Webhook-Token` matching `NOTIFY_WEBHOOK_TOKEN` if configured. It validates the message contract and writes sanitized event payloads to `data/notification_outbox.jsonl`.

## Incoming event schema
`event_id` nonempty string; `type` must be `transaction.status_changed`; `transaction_id` pattern `TXN-####`; `status` one of `success`, `failed`, `pending`; `occurred_at` UTC ISO8601 string ending `Z`. All fields required. Fetch the **trusted** transaction record by ID from SQLite. Reject an event whose status does not match the database row; never rely on an arbitrary event-provided city or amount.

## Output notification JSON contract
Required fields: `event_id`, `transaction_id`, `status`, `city`, `weather_summary`, `temperature_c`, `message`, `occurred_at`.
Example: see `starter/fixtures/expected_notification.json`.
- `message` format: `Transaction TXN-1001 succeeded in Hyderabad. Weather: Partly cloudy, 29°C.` (based on the supplied local weather response values).
- `status` must be `success`. Preserve `event_id` and UTC timestamp. Use only fixture weather observation fields. Do not include customer PII or secrets.

## Handling requirements
- Validate JSON, event type/fields, allowlisted city, and transaction consistency; return suitable 400/404/409 codes for invalid/missing/mismatched inputs.
- For `failed`/`pending` events return 200 with `notified: false`.
- For success, retrieve weather; forward valid JSON to `/mock/notify`; return 200 with `notified: true` only after successful receipt. Handle upstream timeout/non-200/malformed JSON with 502/504 and no false success.
- Avoid repeat notifications from the same `event_id` (at least for process lifetime); document behavior.
- Use environment variables `WEATHER_API_KEY`, `NOTIFY_WEBHOOK_TOKEN`, `PORT`, `UPSTREAM_TIMEOUT_SECONDS`; never commit actual credentials, secrets, or a populated `.env`.
- Use modular Python functions, clear README setup and error-case examples. The supplied stub is intentionally incomplete: implement the transaction-to-weather-to-notification flow.

## Authentication and environment configuration
For local integration, `WEATHER_API_KEY` and `NOTIFY_WEBHOOK_TOKEN` are optional environment-supplied strings. If set, pass matching values through `X-API-Key` and `X-Webhook-Token`; if omitted, the local fixture receiver runs without credentials. The .env.example is intentionally blank; never paste real tokens into Postman exports or commit an actual .env file. The provided API specification is the authority for the communication-channel JSON schema; no external operational system credentials are assumed.

## Endpoint examples
`GET http://127.0.0.1:8765/health` -> 200.
`GET http://127.0.0.1:8765/mock/weather?city=Hyderabad` -> fixture JSON.
`POST http://127.0.0.1:8765/webhook/transaction` -> implement using the supplied transaction event fixture.
`POST http://127.0.0.1:8765/mock/notify` -> channel receiver for expected payload.

## QA cases
1. Success event -> exact notification contract, one outbox record.
2. Failed/pending -> no notification.
3. Missing/unknown transaction ID -> reject.
4. Event/DB status mismatch -> reject.
5. Malformed JSON and missing fields -> reject.
6. Unsupported city/weather timeout/unavailable -> clear error, no success notification.
7. Invalid notification token -> no false success.
8. Duplicate `event_id` -> no duplicate outbox append.
9. No hardcoded keys; use masked logs and sanitized error reports.
10. Postman collection executes meaningful success and failure cases.
