# Week 7 - Make the API match my intent

My intent.yaml lists what the lab API should hold: 6 VLANs and 5 ACL entries on 10.66.0.0/16. My sync.py makes the API match it.

- Run with --dry-run: only shows the plan, changes nothing.
- Run without --dry-run: applies the plan, then checks the result.
- show.py prints the API's VLANs and ACL, for the evidence.
- The username and password are only in environment variables, never in a file.
- Evidence: evidence/dry-run.txt, apply.txt, second-run.txt and expiry.txt.

## How sync.py decides what to change

sync.py reads what the API holds first, compares it with the intent, and only plans the differences.

- Created: VLAN 30 (guests) is in my intent but not on the API, so sync.py sends a PUT to /api/v1/vlans/30. VLANs 10 and 20 already match, so they are left alone.
- Deleted: VLAN 99 (old-guest) is on the API but not in my intent, and it is not VLAN 1, so sync.py deletes it. A VLAN with the wrong name would be fixed with a PUT.
- ACL entry: entries cannot be edited or moved, and their order matters. sync.py keeps the entries at the start that already match my intent, deletes the rest, and adds the missing ones in order. On the fresh API all 5 are added, with guests-no-ssh first.
- Second run: nothing is different, so the plan is empty and no write is sent. second-run.txt shows "Plan: 0 change(s)" and the audit still shows 10 writes.

## Why each request is safe to retry

- GET and log in: they do not change anything.
- PUT a VLAN: sending it twice gives the same result.
- DELETE: if the first try worked but the reply was lost, the retry gets 404, which means "already gone".
- POST an ACL entry: every retry uses the same Idempotency-Key and the same body, so the API returns the first result instead of adding the entry again.
- 429: wait for Retry-After. 503 or no reply: wait and retry. 401: log in again.
- In apply.txt, sync.py sent 16 writes including retries, but the audit shows only 10 changes, and two lost POSTs were replayed instead of added twice.
- expiry.txt shows sync.py logging in again when its token expired, and still reaching the intent.

## PUT for VLANs, POST for ACL entries

- A VLAN has its own id, so PUT can create or replace it safely.
- An ACL entry gets its id from the server, so it can only be added with POST, which is not safe to repeat. That is why each POST has an Idempotency-Key.
- My key is made from a run id and a hash of the entry. The run id is picked once when sync.py starts, so the key stays the same for every retry of that entry.
- New key for every attempt: a retry looks like a new request, so a lost reply would create a duplicate.
- Same key for every run: the API remembers old keys. If the entry was deleted later, the next run would get the old answer back and nothing would be added.

## Two people at once

- Both read the same state and plan from it, then their writes clash. Each may delete what the other added, and the result may match neither intent.
- To make it safe, the API would need a version check (an ETag sent back with If-Match, so a write based on old data is refused) or a lock.

## Credentials

- The username and password are only in environment variables, and the token is only kept in memory.
- I checked with git grep that no password or token is in my files. Only labapi.py, the course's own API, contains the lab password, because it defines the lab accounts.
- __pycache__ and devices.json are in .gitignore.

## AI use

I used Claude (Anthropic) to help debug the code (sync.py, show.py, inventory.py and retry_safe.py) and to draft this README. I ran sync.py, collected the evidence myself and checked it against the audit log.