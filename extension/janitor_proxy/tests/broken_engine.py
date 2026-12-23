"""Speaks cli.js's JSON lines but dies or hangs on request, for the child-process tests."""
import json
import sys
import time

for raw in sys.stdin.buffer:
    req = json.loads(raw.decode("utf-8"))
    what = req["args"][0] if req["args"] else ""
    if what == "die":
        sys.exit(1)
    if what == "slow":
        time.sleep(2)
    sys.stdout.buffer.write((json.dumps({"id": req["id"], "ok": True, "value": what}) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
