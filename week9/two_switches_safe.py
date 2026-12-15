#!/usr/bin/env python3
"""Week 9 lab: add VLAN 30 (cameras) across two switches — all or nothing.

The same change as two_switches.py, made safely, in the four phases from the lecture:

  1. Prepare  on every switch: lock the candidate, edit it, validate it
  2. Decide   if any switch failed: discard the changes everywhere, unlock, and stop
  3. Commit   a confirmed commit on every switch
  4. Confirm  check the network, then confirm every commit — or don't, and let them all roll back

    python3 two_switches_safe.py                 # the real thing
    python3 two_switches_safe.py --no-confirm    # commit, then don't confirm: watch both roll back

Finish the functions marked TODO. Each one is a few lines of ncclient: look at nc_vlan.py for the
calls (m.lock, m.edit_config, m.validate, m.commit, m.discard_changes, m.unlock).
"""
import argparse
import os
import sys
import time

from ncclient import manager
from ncclient.operations import RPCError

from two_switches import CHANGES, vlan30

USER = os.environ.get("LAB_USER", "admin")
PASSWORD = os.environ.get("LAB_PASSWORD", "admin")
TIMEOUT = 30  # seconds each switch waits for the confirming commit


def connect(host):
    return manager.connect(host=host, port=830, username=USER, password=PASSWORD, hostkey_verify=False,
                           look_for_keys=False, allow_agent=False, timeout=30)


def prepare(m, host):
    """Lock sw's candidate, load the change into it, and validate it. Raise RPCError if anything fails."""
    m.lock("candidate")                                       # lock the candidate so nobody else can change it
    m.edit_config(target="candidate", config=CHANGES[host])   # load this switch's change into the candidate (not live yet)
    m.validate(source="candidate")                            # ask the switch to check the whole candidate against the model


def discard(m, host):
    """Throw away this switch's candidate changes and release its lock. Must not fail if there's nothing to discard."""
    m.discard_changes()             # throw away whatever is in the candidate, so it matches running again
    try:
        m.unlock("candidate")       # release our lock on the candidate
    except RPCError:
        pass                        # we may never have got the lock (prepare failed early): nothing to release


def commit_confirmed(m, host):
    """A confirmed commit that rolls back by itself unless confirmed within TIMEOUT seconds."""
    m.commit(confirmed=True, timeout=str(TIMEOUT))   # go live now, but roll back after TIMEOUT s unless confirmed (ncclient wants a string)


def confirm(m, host):
    """Confirm the pending commit, and release the lock."""
    m.commit()                      # a plain commit in the same session confirms the pending confirmed commit
    m.unlock("candidate")           # release our lock on the candidate


def check():
    """Is the change working on the whole network? Here: both switches report VLAN 30 as cameras."""
    return all(vlan30(host) == "VLAN 30 is cameras" for host in CHANGES)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-confirm", action="store_true", help="commit, but never confirm")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # show each line at once, even through | tee

    sessions = {host: connect(host) for host in CHANGES}  # stay connected until the end

    print("1. Prepare")
    failed = None
    for host, m in sessions.items():
        try:
            prepare(m, host)
            print(f"   {host}: locked, edited, validated")
        except RPCError as e:
            print(f"   {host}: FAILED — {e.tag}: {e.message}")
            failed = host
            break

    print("2. Decide")
    if failed:
        for host, m in sessions.items():
            discard(m, host)
            print(f"   {host}: changes discarded, unlocked")
        print("\nNothing was committed anywhere.")
    else:
        print("   every switch prepared: go ahead")
        print(f"3. Commit (confirmed, {TIMEOUT} s)")
        for host, m in sessions.items():
            commit_confirmed(m, host)
            print(f"   {host}: committed — rolls back in {TIMEOUT} s unless confirmed")

        print("4. Confirm")
        if check() and not a.no_confirm:
            for host, m in sessions.items():
                confirm(m, host)
                print(f"   {host}: confirmed")
        else:
            print(f"   not confirming — waiting {TIMEOUT + 3} s for every switch to roll back by itself…")
            time.sleep(TIMEOUT + 3)

    print("\nWhat the network looks like now:")
    for host in CHANGES:
        print(f"  {host}: {vlan30(host)}")
    for m in sessions.values():
        m.close_session()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
