"""Run all 16 acceptance scenarios against an isolated local fixture server."""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import app

server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
port = server.server_address[1]
base = f"http://127.0.0.1:{port}"
os.environ["LOCAL_API_BASE_URL"] = base
os.environ["PORT"] = str(port)
os.environ.pop("WEATHER_API_KEY", None)
os.environ.pop("NOTIFY_WEBHOOK_TOKEN", None)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()

def call(path, method="GET", payload=None, raw=None, headers=None):
    data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
    req = Request(base + path, data=data, headers=headers or {}, method=method)
    try:
        with urlopen(req, timeout=3) as r:
            return r.status, json.loads(r.read().decode())
    except HTTPError as e:
        body=e.read().decode()
        try: body=json.loads(body)
        except ValueError: pass
        return e.code, body

def event(txn, status="success", event_id=None):
    return {"event_id": event_id or f"accept-{txn}-{status}", "type":"transaction.status_changed",
            "transaction_id":txn,"status":status,"occurred_at":"2026-11-20T10:30:00Z"}

results=[]
def check(test_id, name, condition, detail=""):
    ok=bool(condition)
    results.append((test_id,name,ok,detail))
    print(f"{'PASS' if ok else 'FAIL'} {test_id} {name} {detail}")

try:
    status, body=call("/health"); check("T01","Health endpoint",status==200 and body.get("status")=="ok",str(status))
    status, body=call("/mock/weather?city=Hyderabad"); check("T02","Known city weather",status==200 and isinstance(body.get("observation",{}).get("temperature_c"),(int,float)),str(status))
    status, body=call("/mock/weather?city=Unknown"); check("T03","Unknown city weather",status==404,str(status))
    status, body=call("/transactions/TXN-1001"); check("T04","Known transaction",status==200 and body.get("city")=="Hyderabad",str(status))
    # T05 success and receiver outbox
    outbox=ROOT/"data"/"notification_outbox.jsonl"
    if outbox.exists(): outbox.unlink()
    status, body=call("/webhook/transaction","POST",event("TXN-1001",event_id="evt-txn-1001-success"))
    rows=outbox.read_text().splitlines() if outbox.exists() else []
    expected_notification=json.loads((ROOT/"fixtures"/"expected_notification.json").read_text())
    actual_notification=json.loads(rows[0]) if rows else {}
    check("T05","Success forwarded with exact notification",status==200 and body.get("notified") is True and len(rows)==1 and actual_notification==expected_notification,str((status,body,len(rows),actual_notification==expected_notification)))
    status, body=call("/webhook/transaction","POST",event("TXN-1002","failed"))
    check("T06","Failed status not notified",status==200 and body.get("notified") is False,str((status,body)))
    status, body=call("/webhook/transaction","POST",event("TXN-1003","pending"))
    check("T07","Pending status not notified",status==200 and body.get("notified") is False,str((status,body)))
    status, body=call("/webhook/transaction","POST",raw=b'{"event_id":')
    check("T08","Malformed JSON",status==400,str(status))
    status, body=call("/webhook/transaction","POST",{"type":"transaction.status_changed","transaction_id":"TXN-1001"})
    check("T09","Missing required field",status==400,str(status))
    status, body=call("/webhook/transaction","POST",event("TXN-9999"))
    check("T10","Unknown transaction",status==404,str(status))
    status, body=call("/webhook/transaction","POST",event("TXN-1001","failed"))
    check("T11","Database status mismatch",status==409,str(status))
    status, body=call("/webhook/transaction","POST",event("TXN-1001",event_id="evt-txn-1001-success"))
    rows2=outbox.read_text().splitlines() if outbox.exists() else []
    check("T12","Duplicate event blocked",status==200 and body.get("duplicate") is True and len(rows2)==1,str((status,body,len(rows2))))
    # T13 invalid weather provider schema
    original=app._json_request
    def bad_weather(url, method="GET", payload=None, headers=None):
        if "/mock/weather" in url: return 200, {"city":"Hyderabad","observation":{}}
        return original(url,method,payload,headers)
    with patch.object(app,"_json_request",side_effect=bad_weather):
        status, body=app.integrate_transaction_event(event("TXN-1004",event_id="accept-weather-invalid"))
    check("T13","Invalid weather response rejected",status==502 and "error" in body,str((status,body)))
    # T14 receiver rejection
    def reject_receiver(url, method="GET", payload=None, headers=None):
        if method=="POST": return 503, {"error":"simulated receiver failure"}
        return original(url,method,payload,headers)
    with patch.object(app,"_json_request",side_effect=reject_receiver):
        status, body=app.integrate_transaction_event(event("TXN-1005",event_id="accept-receiver-fail"))
    check("T14","Receiver rejection handled",status==502 and "error" in body,str((status,body)))
    # T15 receiver token enforcement
    os.environ["NOTIFY_WEBHOOK_TOKEN"]="test-only-token"
    status, body=call("/mock/notify","POST",json.loads((ROOT/"fixtures"/"expected_notification.json").read_text()))
    check("T15","Receiver token enforcement",status==401,str(status))
    os.environ.pop("NOTIFY_WEBHOOK_TOKEN",None)
    # T16 outbound privacy
    sent=json.loads(rows[0]) if rows else {}
    forbidden={"customer_name","customer_email","bank_account","card_number","payment_token","amount_inr","api_key"}
    check("T16","Outbound payload privacy",not (forbidden & sent.keys()) and set(sent)==app.REQUIRED_NOTIFICATION, str(sorted(sent.keys())))
    # Supplemental timeout checks beyond the client's 16 acceptance scenarios.
    def weather_timeout(url, method="GET", payload=None, headers=None):
        if "/mock/weather" in url: raise TimeoutError("simulated weather timeout")
        return original(url,method,payload,headers)
    with patch.object(app,"_json_request",side_effect=weather_timeout):
        status, body=app.integrate_transaction_event(event("TXN-1008",event_id="supp-weather-timeout"))
    check("S17","Weather timeout returns 504",status==504,str((status,body)))
    def receiver_timeout(url, method="GET", payload=None, headers=None):
        if method=="POST": raise TimeoutError("simulated receiver timeout")
        return original(url,method,payload,headers)
    with patch.object(app,"_json_request",side_effect=receiver_timeout):
        status, body=app.integrate_transaction_event(event("TXN-1009",event_id="supp-receiver-timeout"))
    check("S18","Receiver timeout returns 504",status==504,str((status,body)))
finally:
    server.shutdown()
    server.server_close()
passed=sum(1 for _,_,ok,_ in results if ok)
print(f"\nTEST SUMMARY: {passed}/{len(results)} passed (16 client acceptance + 2 supplemental timeout checks)")
if passed != len(results): sys.exit(1)
