#!/usr/bin/env python3
"""Week 7 lab, Step 4: add one ACL entry — and if the response gets lost, try again, SAFELY.

Run it in the client container, with your token in the environment:
    python3 retry_safe.py NNNN

The difference from retry_naive.py: one Idempotency-Key is chosen once, before the first
attempt, and every retry sends the same key with the same body. If an earlier attempt was
applied but its response was lost, the API recognises the key and replays the first result
(Idempotent-Replayed: true) instead of adding the entry again.
"""
import json
import os
import sys
import time
import uuid

import requests

API = os.environ.get("LAB_API_URL", "http://api:8000")
TOKEN = os.environ["LAB_API_TOKEN"]  # export LAB_API_TOKEN=... first; never write it in this file

if len(sys.argv) != 2 or not sys.argv[1].isdigit() or len(sys.argv[1]) != 4:
    sys.exit("usage: python3 retry_safe.py <last 4 digits of your student ID>")
NN = int(sys.argv[1][2:])

ENTRY = {
    "action": "deny",
    "src": f"10.{NN}.30.0/24",
    "dst": f"10.{NN}.20.0/24",
    "protocol": "tcp",
    "port": 22,
    "description": "guests may not SSH to servers",
}
BODY = json.dumps(ENTRY, sort_keys=True)  # the exact same bytes on every attempt
KEY = f"retry-safe-{uuid.uuid4()}"        # chosen ONCE, before the first attempt
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", "Idempotency-Key": KEY}
print(f"Idempotency-Key: {KEY}")

for attempt in range(1, 6):
    try:
        r = requests.post(f"{API}/api/v1/acl/entries", data=BODY, headers=HEADERS, timeout=5)
    except (requests.ConnectionError, requests.Timeout) as e:
        print(f"attempt {attempt}: no response ({type(e).__name__}) — retrying with the same key")
        time.sleep(1)
        continue
    if r.status_code in (429, 503):
        wait = int(r.headers.get("Retry-After", "1"))
        print(f"attempt {attempt}: {r.status_code} — waiting {wait}s")
        time.sleep(wait)
        continue
    replayed = r.headers.get("Idempotent-Replayed") == "true"
    print(f"attempt {attempt}: {r.status_code} {r.reason}{' (replayed: already applied)' if replayed else ''}: {r.json()}")
    break
else:
    sys.exit("gave up after 5 attempts")
