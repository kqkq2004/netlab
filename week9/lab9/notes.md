# Week 9 Lab Notes

## Step 1 - NETCONF by hand

### The switch's hello
- Candidate datastore: urn:ietf:params:netconf:capability:candidate:1.0
- Confirmed commit: urn:ietf:params:netconf:capability:confirmed-commit:1.1
- Module: example-vlans (namespace urn:example:vlans, revision 2026-11-27)
- My session ID: 1
- Also offered: base:1.0 and base:1.1, validate:1.1, rollback-on-error:1.0
- Not offered: :writable-running, so running can only be changed through the candidate and a commit.

### get-config vs get
- get-config (message-id 1) returned only configuration from the running datastore: VLANs 1 and 10, and port settings (access-vlan, enabled, trunk-vlans).
- get (message-id 2, filtered to ports) returned configuration plus state: every port also has oper-status (up/down), e.g. eth4 is enabled=false so oper-status=down.
- Why: oper-status is config false in the YANG model. It is what the switch reports, not something anyone sets, so it is not in any configuration datastore and get-config leaves it out.

### message-id
- Every rpc-reply carries the message-id of the rpc it answers (1, 2, 3), so the client can match each reply to its request, even with several requests in flight.

### close-session
- close-session got <ok/> and the switch closed the SSH session.


## Step 2 - NETCONF from Python (ncclient)

- First run (session 2): lock, edit-config (candidate), validate, commit, unlock all returned <ok/>. get-config shows VLAN 30 cameras and eth3 access-vlan 30.
- Second run (session 3): nothing failed. merge makes the data what you asked for; VLAN 30 was already cameras, so there was nothing to change.
- --op create: edit-config failed with error-tag data-exists, error-path /example-vlans:vlans/vlan[id='30'], "Node vlan to be created already exists". create only adds; it refuses if the entry exists. Useful when you must not silently take over someone else's VLAN 30 (like sw2's legacy-printers in Step 6). The script discarded the candidate, so nothing was committed.
- --name Cameras: edit-config failed with invalid-value, error-path /example-vlans:vlans/vlan[id='30']/name. The Week 8 pattern rule [a-z][a-z0-9-]* (must start with a lowercase letter) stopped it, at edit-config, before validate or commit. Nothing was committed.
- --target running: edit-config failed with operation-not-supported, "no :writable-running capability". The hello in Step 1 offered :candidate but not :writable-running, so the only way to change running is to edit the candidate and commit.

### Locks
- Terminal 3 held the candidate lock (session 7). In terminal 1, nc_vlan.py (session 8) failed at <lock>: lock-denied, "the candidate is already locked by session 7". error-info/session-id = 7 tells you who holds it.
- rc_vlan.py (RESTCONF POST) was refused with 409 in-use: the candidate datastore is locked by NETCONF session 7. RESTCONF has no lock of its own, but the device's lock covers every protocol.
- Ctrl-C in terminal 3 ended session 7 and released the lock.

### Confirmed commit
- nc_vlan.py --confirmed 60 (session 10): CONFIRMED COMMIT at 08:23:12. RESTCONF GET of VLAN 30 returned 200 for 60 s, then at 08:24:12 the log shows "ROLLBACK: no confirming commit within 60 s" and GET returned 404.
- Second run (session 11), Ctrl-C after a few seconds: the session ended at 08:24:53 and the switch rolled back at the same second ("session 11 ended before confirming its commit"). It does not wait for the timeout, because nobody can confirm any more.
- nc_vlan.py --delete (session 12) put sw1 back to its starting state.

### Framing
- My hand-typed session 1 used base:1.0 with ]]>]]> framing; ncclient's sessions used base:1.1 with chunked framing.


## Step 3 - RESTCONF

### Finding the API
- /.well-known/host-meta returned an XRD with <Link rel='restconf' href='/restconf'/>: the client discovers the API root instead of hard-coding it.
- /restconf returned the root resource (data, operations, yang-library-version 2019-01-04).
- GET example-vlans:vlans returned id, name and member-count (VLAN 1: 0, VLAN 10: 3 = eth1, eth2, uplink).
- ?content=config left out member-count: it is config false (state), the same split as NETCONF get vs get-config.
- ports/port=eth4/oper-status returned "down" (eth4 is enabled=false).

### The change
- POST to example-vlans:vlans -> 201 Created, Location: /restconf/data/example-vlans:vlans/vlan=30.
- PATCH to ports/port=eth3 -> 204 No Content. Two requests in total.
- Running it again: POST -> 409 Conflict, data-exists. POST behaves like NETCONF create (PATCH behaves like merge).

### Errors
- --name Cameras: 400 Bad Request with ietf-restconf:errors containing error-type (application), error-tag (invalid-value), error-path (/example-vlans:vlans/vlan[id='30']/name) and error-message (the pattern message).
- Same fields and same values as Step 2's rpc-error; only the wrapping differs (JSON vs XML), RESTCONF adds an HTTP status code, and NETCONF adds error-severity.

### Half a change
- --port eth9: POST VLAN 30 -> 201, then PATCH eth9 -> 404 data-missing. VLAN 30 was still there afterwards (curl -> 200).
- Each RESTCONF request applies on its own: no candidate, no transaction across requests.
- To clean up, the client must send its own DELETE for VLAN 30. If it crashes first, nobody cleans up.
- Meanwhile, any other client sees a half-made change: VLAN 30 with no ports in it.
- Cleaned up with rc_vlan.py --delete (the 404 on eth3's access-vlan is expected: eth3 was never changed).


## Step 4 - gNMI

- Capabilities: model example-vlans (WIC2005 course, 2026-11-27), encodings json and json_ietf, gNMI 0.8.0. pygnmi also asks for them when it connects, so the log shows Capabilities twice.
- One Set carried both updates (/vlans/vlan[id=30] name=cameras and /ports/port[name=eth3] access-vlan=30); the response listed two UPDATE results. Get showed VLAN 30 cameras (member-count 1) and eth3 in VLAN 30.

### --also-bad
- One Set with the two good updates plus /vlans/vlan[id=5000]. gRPC status INVALID_ARGUMENT: "Unsatisfied range - value 5000 is out of the allowed range".
- The Get afterwards shows only VLANs 1 and 10 and eth3 without access-vlan: neither good update was applied. A gNMI Set is one transaction.
- Compare Step 3: RESTCONF left half the change behind (VLAN 30 without its port); gNMI applied none of it.

### Streaming
- Subscribe STREAM / ON_CHANGE to /ports/port[name=eth3]/oper-status: the first update was the current value "up" with sync_response: true ("that's everything as it is now").
- Each RESTCONF PATCH of eth3's enabled leaf arrived at once as oper-status down / up, with no polling. A change made through RESTCONF was seen through gNMI: all three protocols share one


## Step 6 - Two switches

### The obvious way (two_switches.py)
- sw1 committed; sw2 refused with data-exists, because sw2 already had VLAN 30 legacy-printers and the script uses create.
- Each switch's commit was all-or-nothing, but the change as a whole was not: the network was left mixed (sw1 cameras, sw2 legacy-printers). This is the transaction boundary: one transaction per device.
- Put sw1 back with nc_vlan.py --delete.

### The safe way (two_switches_safe.py)
- safe-1.txt: sw1 prepared; sw2 FAILED in Prepare (data-exists). Decide discarded both candidates and unlocked. Nothing was committed anywhere: sw1 no VLAN 30, sw2 still legacy-printers.
- safe-2.txt: deleted sw2's old VLAN 30 with RESTCONF, then --no-confirm. Both prepared, both made a confirmed commit (30 s), nothing confirmed. Both switches rolled back by themselves (ROLLBACK in the log): both show no VLAN 30.
- safe-3.txt: both prepared, committed, the check saw VLAN 30 cameras on both, both confirmed. Both now have VLAN 30 cameras.

### Questions
1. Could you write this with RESTCONF alone? No. RESTCONF has no candidate (you can't load and validate a change without applying it), no lock of its own, and no confirmed commit. Every request goes live at once, so a failure on sw2 leaves sw1 changed and the script must send its own DELETEs to undo it. If the script crashes first, nobody undoes it.
2. With gNMI alone? Its atomic Set makes the change all-or-nothing on one switch: sw1's VLAN and port go in together or not at all. It does not give a transaction across two switches, a way to prepare and validate without applying, locks, or automatic rollback. sw1's Set can succeed and sw2's fail, leaving the same mixed network.
3. Crash between phase 3 and phase 4: both switches have confirmed commits pending. When the script dies its NETCONF sessions end, and each switch rolls back at once (or at the latest after 30 s), because a confirmed commit without a persist-id belongs to its session and is undone unless confirmed. The network goes back to how it was.
   Crash after confirming sw1 but before confirming sw2: sw1's change is permanent, sw2 rolls back, so the network is mixed again. Confirmed commit makes the window very small but cannot remove it; you still need a check afterwards (or a persistent confirmed commit that another process can confirm).

## Wrap-up

1. The hello offered base:1.1, but my hand-typed session used ]]>]]>: my own hello offered only base:1.0, and both sides use the highest version they share, so it was 1.0 with the ]]>]]> end-of-message marker. 1.1's chunked framing needs a byte count before every chunk, which is impractical to type by hand. ncclient offers base:1.1, so it uses chunked framing (the log shows "base:1.1, chunked framing").
2. I'd rather get create's data-exists than merge's silent success when the entry may already exist and mean something else, like sw2's VLAN 30 legacy-printers. merge would quietly rename it to cameras and take over the printers' VLAN; create stops and tells me, so a person can decide.
3. Automation that runs again and again wants gNMI's behaviour: all or nothing. A failed run leaves the device exactly as before, so the next run starts from a known state and can simply retry. RESTCONF's half-applied change leaves leftovers that every later run must detect and clean up, and they build up as drift.
4. All three protocols change the same datastore. If a NETCONF lock only stopped NETCONF, a RESTCONF or gNMI client could change running between my validate and my commit, and I would commit on top of a configuration I never checked, or overwrite their change. The lock only means "nobody else changes this while I work" if it covers every way in.
5. In Week 10's automation at scale I'd use a confirmed commit for every rollout to many devices, and especially for changes that could cut off my own access (management VLAN, ACLs, routing, uplinks): commit confirmed, run health and reachability checks, and confirm only if they pass. If a device becomes unreachable, nobody can confirm, so it rolls itself back.