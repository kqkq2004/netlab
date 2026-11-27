#!/usr/bin/env python3
"""Print what the lab API holds now: GET /api/v1/vlans and GET /api/v1/acl/entries.

For the evidence files. It reuses sync.py's client, so it copes with the chaos (503s, 429s,
expired tokens) and prints the two responses exactly as the API sent them.
    python3 show.py
"""
from sync import Client

c = Client()
for path in ("/api/v1/vlans", "/api/v1/acl/entries"):
    print(f"== GET {path}")
    print(c.call("GET", path).text.rstrip())
