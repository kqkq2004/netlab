#!/usr/bin/env python3
"""Week 8: make the lab API hold exactly what intent.yaml says, if the model accepts it.

    python3 sync.py intent.yaml --dry-run    # print the plan; change nothing
    python3 sync.py intent.yaml              # plan, apply, then check the result

Reads LAB_API_URL (default http://api:8000), LAB_USERNAME and LAB_PASSWORD from the environment.
No token or password is ever written in this file.

First, the gate: validate.py checks intent.yaml against wic2005-intent.yang with yanglint. If the
intent is invalid, sync.py prints why and stops, before it logs in or sends any request.

How it stays safe:
  - It reads the current state first and plans only the differences, so a second run on a
    converged API plans nothing and sends no write.
  - VLANs are created and renamed with PUT, and removed with DELETE: both idempotent, so a lost
    response is simply retried. A DELETE retried after a lost response may get 404: the VLAN is
    gone, which is what we wanted.
  - ACL entries can only be added with POST, which is not idempotent. Each POST carries an
    Idempotency-Key chosen once, before its first attempt, and every retry resends the same key
    with the same bytes, so a lost response can't create a duplicate.
  - 429: wait Retry-After. 503 and lost responses: back off (1, 2, 4 … s plus jitter) and retry,
    but only requests that are safe to retry. 401 (expired token): log in again and resend.
  - Afterwards it reads everything back and says whether the API matches the intent.
"""
import hashlib
import json
import os
import random
import sys
import time
import uuid

import requests
import yaml

from validate import validate

API = os.environ.get("LAB_API_URL", "http://api:8000")
MAX_TRIES = 12


# ---------------------------------------------------------------- the intent

def load_intent(path):
    """Read intent.yaml. Returns (vlans {id: name}, acl [entry, ...]).

    No checks here: validate() has already checked the file against wic2005-intent.yang, so the
    rules live in the model, not in Python.
    """
    with open(path) as f:
        doc = yaml.safe_load(f)
    vlans = {v["id"]: v["name"] for v in doc["vlans"]}
    acl = [normalise(e) for e in doc["acl"]]
    return vlans, acl


def normalise(e):
    """An ACL entry in the form the API stores it, so intent and API can be compared field by field."""
    return {
        "action": e.get("action"),
        "src": str(e.get("src")),
        "dst": str(e.get("dst")),
        "protocol": e.get("protocol", "any"),
        "port": e.get("port"),
        "description": str(e.get("description", "")),
    }


def describe(e):
    port = "" if e["port"] is None else f"/{e['port']}"
    return f"{e['action']} {e['src']} -> {e['dst']} {e['protocol']}{port} ({e['description']})"


# ---------------------------------------------------------------- talking to the API

class Client:
    """A logged-in session that copes with everything the lab API does."""

    def __init__(self):
        self.token = None
        self.requests = 0
        self.writes = 0

    def login(self):
        try:
            user, password = os.environ["LAB_USERNAME"], os.environ["LAB_PASSWORD"]
        except KeyError:
            sys.exit("Set LAB_USERNAME and LAB_PASSWORD in the environment first.")
        # Logging in changes nothing on the API, so it is safe to retry.
        for attempt in range(1, MAX_TRIES + 1):
            self.requests += 1
            try:
                r = requests.post(f"{API}/api/v1/auth/token", json={"username": user, "password": password}, timeout=5)
            except (requests.ConnectionError, requests.Timeout):
                self.backoff(attempt, "login: no response")
                continue
            if r.status_code == 401:
                sys.exit("login refused: check LAB_USERNAME and LAB_PASSWORD")
            r.raise_for_status()
            self.token = r.json()["token"]
            print(f"  (logged in as {user})")
            return
        sys.exit("login: gave up")

    def backoff(self, attempt, why):
        wait = min(2 ** (attempt - 1), 4) + random.uniform(0, 0.5)
        print(f"  {why}: retrying in {wait:.1f}s")
        time.sleep(wait)

    def call(self, method, path, body=None, idem_key=None, safe_to_retry=True):
        """Send one request until it succeeds. Returns the response (2xx), or 404 for a DELETE.

        safe_to_retry: whether a lost response or a 503 may be retried. Every write this script
        sends is idempotent (PUT, DELETE) or carries an Idempotency-Key (POST), so all are.
        """
        if self.token is None:
            self.login()
        data = None if body is None else json.dumps(body, sort_keys=True)  # same bytes on every attempt
        attempt = 0
        while True:
            attempt += 1
            if attempt > MAX_TRIES:
                sys.exit(f"{method} {path}: gave up after {MAX_TRIES} tries")
            headers = {"Authorization": f"Bearer {self.token}"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if idem_key:
                headers["Idempotency-Key"] = idem_key
            self.requests += 1
            if method != "GET":
                self.writes += 1
            try:
                r = requests.request(method, f"{API}{path}", data=data, headers=headers, timeout=5)
            except (requests.ConnectionError, requests.Timeout) as e:
                if not safe_to_retry:
                    sys.exit(f"{method} {path}: no response, and it isn't safe to retry: stopping")
                self.backoff(attempt, f"{method} {path}: no response ({type(e).__name__})")
                continue
            if r.status_code == 401:
                print("  401: token expired, logging in again")
                self.login()
                attempt -= 1  # an expired token isn't a failure of the request itself
                continue
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                print(f"  429: rate limited, waiting {wait:g}s")
                time.sleep(wait)
                attempt -= 1
                continue
            if r.status_code == 503:
                if not safe_to_retry:
                    sys.exit(f"{method} {path}: 503, and it isn't safe to retry: stopping")
                self.backoff(attempt, f"{method} {path}: 503")
                continue
            if method == "DELETE" and r.status_code == 404:
                return r  # already gone: a lost response to an earlier attempt, most likely
            if not r.ok:
                sys.exit(f"{method} {path}: {r.status_code} {r.text.strip()}")
            if r.headers.get("Idempotent-Replayed") == "true":
                print(f"  {method} {path}: replayed (an earlier attempt was applied; its response was lost)")
            return r

    def state(self):
        """The API's current VLANs {id: name} and ACL entries (in order, with their ids)."""
        vlans = {v["id"]: v["name"] for v in self.call("GET", "/api/v1/vlans").json()["items"]}
        acl = sorted(self.call("GET", "/api/v1/acl/entries").json()["items"], key=lambda e: e["id"])
        return vlans, acl


# ---------------------------------------------------------------- planning

def plan(want_vlans, want_acl, have_vlans, have_acl):
    """The writes that make the API match the intent, as a list of (method, path, body, text)."""
    steps = []
    for vid, name in sorted(want_vlans.items()):
        if vid not in have_vlans:
            steps.append(("PUT", f"/api/v1/vlans/{vid}", {"name": name}, f"create VLAN {vid} {name}"))
        elif have_vlans[vid] != name:
            steps.append(("PUT", f"/api/v1/vlans/{vid}", {"name": name},
                          f"rename VLAN {vid} {have_vlans[vid]} -> {name}"))
    for vid in sorted(have_vlans):
        if vid != 1 and vid not in want_vlans:
            steps.append(("DELETE", f"/api/v1/vlans/{vid}", None, f"delete VLAN {vid} {have_vlans[vid]}"))

    # An ACL is checked in order, and entries can't be edited or moved: only added at the end
    # or deleted. Keep the longest prefix that already matches; delete everything after it and
    # append the rest of the intent in order.
    have = [normalise(e) for e in have_acl]
    keep = 0
    while keep < min(len(have), len(want_acl)) and have[keep] == want_acl[keep]:
        keep += 1
    for e in have_acl[keep:]:
        steps.append(("DELETE", f"/api/v1/acl/entries/{e['id']}", None,
                      f"delete ACL entry {e['id']}: {describe(normalise(e))}"))
    for e in want_acl[keep:]:
        steps.append(("POST", "/api/v1/acl/entries", e, f"add ACL entry: {describe(e)}"))
    return steps


def idempotency_key(run_id, entry):
    """One key per entry per run: the same on every retry, different on the next run."""
    digest = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()[:16]
    return f"sync-{run_id}-{digest}"


# ---------------------------------------------------------------- main

def main():
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry_run = "--dry-run" in sys.argv[1:]
    if len(args) != 1:
        sys.exit("usage: python3 sync.py intent.yaml [--dry-run]")
    ok, why = validate(args[0])
    if not ok:
        print(f"INVALID: {args[0]} doesn't match wic2005-intent.yang, so nothing was planned or sent.")
        print(why)
        sys.exit(1)
    print(f"VALID: {args[0]} matches wic2005-intent.yang")
    want_vlans, want_acl = load_intent(args[0])

    c = Client()
    have_vlans, have_acl = c.state()
    steps = plan(want_vlans, want_acl, have_vlans, have_acl)
    print(f"Plan: {len(steps)} change(s)")
    for _, _, _, text in steps:
        print(f"  - {text}")
    if not steps:
        print("  (nothing to do: the API already matches the intent)")
    if dry_run:
        print(f"Dry run: nothing changed. {c.requests} requests sent, 0 writes.")
        return

    run_id = uuid.uuid4().hex[:12]
    for method, path, body, text in steps:
        key = idempotency_key(run_id, body) if method == "POST" else None
        c.call(method, path, body, idem_key=key)
        print(f"  done: {text}")

    got_vlans, got_acl = c.state()
    got_acl = [normalise(e) for e in got_acl]
    want_all_vlans = {**want_vlans, 1: got_vlans.get(1, "default")}
    vlans_ok, acl_ok = got_vlans == want_all_vlans, got_acl == want_acl
    print(f"Check: VLANs {'match' if vlans_ok else 'DO NOT match'}, ACL {'matches' if acl_ok else 'DOES NOT match'} "
          f"({len(got_vlans) - 1} VLANs besides VLAN 1, {len(got_acl)} ACL entries).")
    print(f"{c.requests} requests sent, {c.writes} of them writes (retries included).")
    if not (vlans_ok and acl_ok):
        sys.exit("RESULT: the API does NOT match the intent")
    print("RESULT: the API matches the intent")


if __name__ == "__main__":
    main()
