# Week 9 - Comparing NETCONF, RESTCONF and gNMI (Step 5)

Same change each time: VLAN 30 "cameras" on sw1, and eth3 into it.

| | NETCONF | RESTCONF | gNMI |
|---|---|---|---|
| Transport and port | SSH (subsystem "netconf"), TCP 830 | HTTPS (HTTP over TLS), TCP 443 | gRPC over HTTP/2, TCP 9339 (no TLS in this lab) |
| Encoding | XML | JSON (RFC 7951, application/yang-data+json) | Protobuf messages, values as JSON_IETF |
| Messages for the change | 5 RPCs: lock, edit-config, validate, commit, unlock | 2 requests: POST (VLAN), PATCH (port) | 1 Set (two updates inside) |
| Bytes, both ways, for the change | 2081 (1381 in + 700 out) | 1062 (763 in + 299 out) | 194 (114 in + 80 out) |
| What an error looks like | rpc-error in XML: error-type, error-tag, error-severity, error-path, error-message (error-info, e.g. the session holding a lock) | HTTP status (400/404/409) plus ietf-restconf:errors JSON with the same fields as rpc-error | gRPC status code (e.g. INVALID_ARGUMENT) plus a text message |
| What was all-or-nothing | Each edit-config (rollback-on-error), and the commit: the whole candidate goes live at once, so the whole change was one transaction | Only each single request: the POST stayed even when the PATCH failed | The whole Set: one bad update meant none was applied |
| Can you stage a change and apply it later? | Yes: edit and validate the candidate, commit later; confirmed commit rolls back unless confirmed | No: every request goes straight to running | No: a Set goes straight to running |
| Can you be told when something changes? | Not on this switch (it offered no notification capability); polling with get | Not in this lab; you poll with GET | Yes: Subscribe (STREAM, ON_CHANGE) pushed every change at once |
| You'd choose it for... | Safe configuration changes that need transactions, locks, validation and confirmed commit | Simple scripts, web tools and quick reads or single changes (works with curl) | Streaming telemetry and fast, atomic changes at scale |

## Which protocol used the most bytes, and why?
- NETCONF used the most: XML is verbose (namespaces, opening and closing tags, the <rpc>/<rpc-reply> wrappers with message-ids), and the change took 5 separate round trips (lock, edit-config, validate, commit, unlock), each with its own reply.
- RESTCONF was smaller: compact JSON and 2 requests, but each request still carries HTTP headers (Authorization, Content-Type, Host).
- gNMI used the least: one Set, binary protobuf, no per-request text headers.

## Does that matter?
- For one change: no. A couple of kilobytes once is nothing on any network; safety (transactions, validation, rollback) matters far more.
- For a counter every second from 2,000 switches: yes. That is 2,000 messages per second, all day. Polling with NETCONF or RESTCONF would mean 2,000 full requests and replies per second, each with XML or HTTP overhead. gNMI streaming pushes only the changed value in a small protobuf message over one long-lived connection per switch, with no request needed each time. That is what gNMI telemetry is built for.