"""Starter smoke checks; run with server running at localhost:8765."""
import json
import sqlite3
import urllib.request
from pathlib import Path
base = 'http://127.0.0.1:8765'
for route in ('/health', '/mock/weather?city=Hyderabad', '/transactions/TXN-1001'):
    with urllib.request.urlopen(base + route, timeout=3) as response:
        assert response.status == 200
        assert isinstance(json.load(response), dict)
root = Path(__file__).resolve().parents[1]
with sqlite3.connect(root / 'data' / 'transactions.sqlite3') as conn:
    assert conn.execute('SELECT count(*) FROM transactions').fetchone()[0] == 12
for name in ('event_success.json','event_failed.json','event_pending.json','expected_notification.json'):
    assert isinstance(json.loads((root/'fixtures'/name).read_text(encoding='utf-8')),dict)
print('PASS: starter mock endpoints, SQLite fixtures, JSON fixtures')
