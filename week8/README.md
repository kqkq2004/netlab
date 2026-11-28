# Week 8 - Give my intent a schema

My Week 7 intent.yaml used to keep its rules in comments, and sync.py checked some of them in Python. Now the rules are a YANG model, wic2005-intent.yang, and the model sits in front of the network: an intent that breaks it never reaches a plan or the API.

- wic2005-intent.yang: the model (revision 2). old/ holds revision 1.
- validate.py: turns intent.yaml into the model's JSON and checks it with yanglint. It only translates; every rule is in the model.
- sync.py: Week 7's sync.py, but it calls validate() first and stops if the intent is invalid. The Python checks from Week 7's load_intent() are removed.
- tests/: good.yaml and 21 bad-*.yaml files, each breaking one rule. run_tests.sh runs them all.
- evidence/: tests.txt, gate.txt and update.txt.

## How the model enforces each rule

- VLAN ids 2 to 4094: a uint16 with range "2..4094".
- Each VLAN once: the vlans list is keyed by id, so a repeated id is a duplicate key.
- At least 6 VLANs: min-elements 6.
- VLAN names: a string with length "1..32" and the pattern [A-Za-z0-9_-]+.
- At least 4 ACL entries: min-elements 4.
- Every entry has a unique description: the acl list is keyed by description, so it is required and can't repeat. ordered-by user keeps the ACL's order.
- Addresses only from my block, always with a length: src and dst use my own type, an inet:ipv4-prefix with a pattern that only allows 10.66.x.x with a length from /16 to /32.
- At least one permit, one deny and one entry with a port: three must statements on the intent container, with count-style checks (acl[action = 'permit'], acl[action = 'deny'], acl/port).
- A port only on tcp or udp: when "../protocol = 'tcp' or ../protocol = 'udp'". Because protocol defaults to any, a port with no protocol is rejected too.
- Ports 1 to 65535: inet:port-number with range "1..65535".
- protocol: an enumeration of tcp, udp, icmp and any, with default any.

## Answers

### Rules that YANG can't express well

- Host bits: 10.66.40.5/24 is not a proper network, because its host bits are not zero. My model accepts it, and libyang even turns it into 10.66.40.0/24 without saying anything. The lab API rejects it with a 422 ("src must be a network in CIDR form"). A pattern can't check bits, so this rule belongs where the address is used: in the API or on the device, which applies the configuration and knows what a valid network is.
- Awkward ones: "my block" is a pattern with 66 written into it, and "at least one entry with a port" is a must on the whole container. Unique descriptions only work because I made description the key.

### One model for the whole class

- Instead of writing 66 into the pattern, the model can compare each address with the student_id_last4 in the same file, with a must such as: starts-with(., concat('10.', number(substring(../../student_id_last4, 3)), '.')).
- number() turns "4966" into 66 and "4207" into 7, so the same model works for every student. The pattern for the prefix length stays as it is.

### What would be config false in Week 7's API

- The audit log of changes the server applied.
- The id of each ACL entry, which the server chooses.
- The devices list, with each device's model and os_version, which the devices report.
- (Also each token's expiry, and X-Total-Count.)

### What a model-checked 422 could tell the client

- Now the API only sends a message, such as "id must be a VLAN number from 1 to 4094".
- With my model, the answer could say exactly which node failed (for example /wic2005-intent:intent/vlans[id='4095']/id), which rule it broke, and the model's own error message, in a fixed format a program can read. The client could also check its data with the same model before sending it.

### Which G4 change would break a client

- In my scratch copy I made log mandatory. pyang flagged it: "the mandatory node log is illegally added". My intent.yaml has no log, so it would be rejected, and sync.py would stop for every existing intent. Removing the icmp enum or narrowing the VLAN range would also break clients that use those values.
- My real revision 2 adds log as optional, with a default of false. Every intent that was valid before is still valid, and sync.py doesn't send log to the API, so nothing changes for it.

### A measured value, like round-trip time

- It is state, not configuration: the device measures it, nobody sets it.
- In YANG it is a leaf with config false, for example a leaf rtt with config false and units milliseconds inside each ACL entry.
- I would read it from the operational datastore, which holds configuration and state together.

## AI use

I used Claude (Anthropic) to help write the YANG model, to_json() in validate.py, the changes to sync.py and the test files, and to draft this README. I ran the tests and collected the evidence myself.
