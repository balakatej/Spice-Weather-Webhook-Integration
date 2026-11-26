"""Local fixture API and secure transaction-to-weather webhook integration."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
FIXTURES = BASE / "fixtures"
CITY_FILES = {
    "Hyderabad": "weather_hyderabad.json",
    "Vijayawada": "weather_vijayawada.json",
    "Pune": "weather_pune.json",
}
REQUIRED_NOTIFICATION = {
    "event_id", "transaction_id", "status", "city", "weather_summary",
    "temperature_c", "message", "occurred_at",
}
EVENT_FIELDS = {"event_id", "type", "transaction_id", "status", "occurred_at"}
SEEN_EVENT_IDS: set[str] = set()
SEEN_LOCK = threading.Lock()
EVENT_PROCESS_LOCK = threading.Lock()


def config(name: str, default: str) -> str:
    return os.getenv(name, default)


def upstream_timeout() -> float:
    try:
        return max(0.1, min(float(config("UPSTREAM_TIMEOUT_SECONDS", "4")), 30.0))
    except ValueError:
        return 4.0


def load_transaction(transaction_id: str):
    """Return only trusted, non-customer transaction fields from SQLite."""
    with sqlite3.connect(DATA / "transactions.sqlite3") as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """SELECT transaction_id, city, status, amount_inr, occurred_at
               FROM transactions WHERE transaction_id = ?""",
            (transaction_id,),
        ).fetchone()
    return dict(row) if row else None


def _json_request(url: str, method: str = "GET", payload: dict | None = None,
                  headers: dict | None = None) -> tuple[int, object]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urlopen(request, timeout=upstream_timeout()) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError("upstream response too large")
            return response.status, json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        raw = exc.read(4096)
        try:
            detail = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            detail = {"error": "upstream returned a non-JSON error"}
        return exc.code, detail
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (TimeoutError,)):
            raise TimeoutError("upstream request timed out") from exc
        raise ConnectionError("upstream service unavailable") from exc
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("upstream returned invalid JSON") from exc


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        return parsed.utcoffset() is not None and parsed.utcoffset().total_seconds() == 0
    except ValueError:
        return False


def validate_event(payload: object) -> tuple[dict | None, tuple[int, dict] | None]:
    if not isinstance(payload, dict):
        return None, (400, {"error": "request body must be a JSON object"})
    missing = sorted(EVENT_FIELDS - payload.keys())
    if missing:
        return None, (400, {"error": "missing required fields", "fields": missing})
    if not isinstance(payload["event_id"], str) or not payload["event_id"].strip() or len(payload["event_id"]) > 200:
        return None, (400, {"error": "event_id must be a non-empty string up to 200 characters"})
    if payload["type"] != "transaction.status_changed":
        return None, (400, {"error": "unsupported event type"})
    if not isinstance(payload["transaction_id"], str) or not re.fullmatch(r"TXN-\d{4}", payload["transaction_id"]):
        return None, (400, {"error": "invalid transaction_id; expected TXN-####"})
    if payload["status"] not in ("success", "failed", "pending"):
        return None, (400, {"error": "status must be success, failed or pending"})
    if not _valid_timestamp(payload["occurred_at"]):
        return None, (400, {"error": "occurred_at must be a UTC ISO8601 timestamp ending in Z"})
    return payload, None


def _integrate_transaction_event(payload: dict) -> tuple[int, dict]:
    """Validate, reconcile, enrich and forward one event."""
    event, error = validate_event(payload)
    if error:
        return error
    assert event is not None

    txn = load_transaction(event["transaction_id"])
    if txn is None:
        return 404, {"error": "transaction not found"}
    if txn["status"] != event["status"]:
        return 409, {"error": "event status does not match trusted transaction status"}

    # Non-success statuses are acknowledged only after trusted DB reconciliation.
    if event["status"] in ("failed", "pending"):
        return 200, {"event_id": event["event_id"], "transaction_id": event["transaction_id"], "notified": False}

    with SEEN_LOCK:
        if event["event_id"] in SEEN_EVENT_IDS:
            return 200, {"event_id": event["event_id"], "transaction_id": event["transaction_id"],
                         "notified": False, "duplicate": True}

    port = int(config("PORT", "8765"))
    base_url = config("LOCAL_API_BASE_URL", f"http://127.0.0.1:{port}").rstrip("/")
    timeout = upstream_timeout()

    weather_headers = {"Accept": "application/json"}
    weather_key = os.getenv("WEATHER_API_KEY")
    if weather_key:
        weather_headers["X-API-Key"] = weather_key
    try:
        weather_status, weather = _json_request(
            f"{base_url}/mock/weather?city={txn['city']}", headers=weather_headers
        )
    except TimeoutError:
        return 504, {"error": "weather provider timed out"}
    except (ConnectionError, ValueError):
        return 502, {"error": "weather provider unavailable or returned invalid JSON"}
    if weather_status != 200 or not isinstance(weather, dict):
        return 502, {"error": "weather provider returned an unsuccessful response"}
    observation = weather.get("observation")
    if (weather.get("city") != txn["city"] or not isinstance(observation, dict)
            or not isinstance(observation.get("summary"), str)
            or not isinstance(observation.get("temperature_c"), (int, float))):
        return 502, {"error": "weather provider response does not match the expected schema"}

    summary = observation["summary"]
    temperature = observation["temperature_c"]
    notification = {
        "event_id": event["event_id"],
        "transaction_id": txn["transaction_id"],
        "status": "success",
        "city": txn["city"],
        "weather_summary": summary,
        "temperature_c": temperature,
        "message": (
            f"Transaction {txn['transaction_id']} succeeded in {txn['city']}. "
            f"Weather: {summary}, {temperature}°C."
        ),
        "occurred_at": event["occurred_at"],
    }

    notify_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    notify_token = os.getenv("NOTIFY_WEBHOOK_TOKEN")
    if notify_token:
        notify_headers["X-Webhook-Token"] = notify_token
    try:
        notify_status, acknowledgement = _json_request(
            f"{base_url}/mock/notify", method="POST",
            payload=notification, headers=notify_headers,
        )
    except TimeoutError:
        return 504, {"error": "notification receiver timed out"}
    except (ConnectionError, ValueError):
        return 502, {"error": "notification receiver unavailable or returned invalid JSON"}
    if notify_status != 202 or not isinstance(acknowledgement, dict) or acknowledgement.get("accepted") is not True:
        return 502, {"error": "notification receiver did not accept the notification"}

    # Mark only after receiver acceptance; lock protects concurrent duplicate deliveries.
    with SEEN_LOCK:
        if event["event_id"] in SEEN_EVENT_IDS:
            return 200, {"event_id": event["event_id"], "transaction_id": event["transaction_id"],
                         "notified": False, "duplicate": True}
        SEEN_EVENT_IDS.add(event["event_id"])
    return 200, {"event_id": event["event_id"], "transaction_id": event["transaction_id"], "notified": True}


def integrate_transaction_event(payload: dict) -> tuple[int, dict]:
    """Serialize processing so concurrent deliveries cannot create duplicate alerts."""
    with EVENT_PROCESS_LOCK:
        return _integrate_transaction_event(payload)


class Handler(BaseHTTPRequestHandler):
    def respond(self, status: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/health":
            return self.respond(200, {"status": "ok", "service": "local-transaction-weather"})
        if url.path == "/mock/weather":
            key = os.getenv("WEATHER_API_KEY")
            if key and self.headers.get("X-API-Key") != key:
                return self.respond(401, {"error": "invalid weather API key"})
            city = parse_qs(url.query).get("city", [""])[0]
            filename = CITY_FILES.get(city)
            if not filename:
                return self.respond(404, {"error": "unsupported city"})
            return self.respond(200, json.loads((FIXTURES / filename).read_text(encoding="utf-8")))
        if url.path.startswith("/transactions/"):
            txn_id = url.path.split("/")[-1]
            if not re.fullmatch(r"TXN-\d{4}", txn_id):
                return self.respond(400, {"error": "invalid transaction id"})
            row = load_transaction(txn_id)
            return self.respond(200, row) if row else self.respond(404, {"error": "transaction not found"})
        return self.respond(404, {"error": "route not found"})

    def do_POST(self):
        url = urlparse(self.path)
        if url.path not in ("/mock/notify", "/webhook/transaction"):
            return self.respond(404, {"error": "route not found"})
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if size < 0 or size > 65536:
                return self.respond(413, {"error": "invalid body size"})
            raw = self.rfile.read(size)
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                return self.respond(400, {"error": "request body must be a JSON object"})
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return self.respond(400, {"error": "invalid JSON object"})
        if url.path == "/webhook/transaction":
            status, body = integrate_transaction_event(payload)
            return self.respond(status, body)

        token = os.getenv("NOTIFY_WEBHOOK_TOKEN")
        if token and self.headers.get("X-Webhook-Token") != token:
            return self.respond(401, {"error": "invalid notification token"})
        if not REQUIRED_NOTIFICATION.issubset(payload) or payload.get("status") != "success":
            return self.respond(422, {"error": "invalid notification contract"})
        DATA.mkdir(exist_ok=True)
        with (DATA / "notification_outbox.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return self.respond(202, {"accepted": True})

    def log_message(self, fmt, *args):
        # Do not log bodies, API keys, notification tokens, or customer/payment data.
        print("%s - %s" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    port = int(config("PORT", "8765"))
    print(f"Fixture server listening at http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
