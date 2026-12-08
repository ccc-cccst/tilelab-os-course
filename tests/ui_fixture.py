#!/usr/bin/env python3
"""Temporary real server for manual/CLI browser gates; writes a stop-file contract."""
from run import Run, Server, ROOT, dump
import time

run = Run("1-ui")
server = Server(run, "browser", delay=300)
server.port = 8080
stop = run.evidence / "stop"
success = False
try:
    server.start()
    dump(ROOT / "evidence/ui-control.json", {"url": "http://127.0.0.1:8080", "stop_file": str(stop), "evidence": str(run.evidence)})
    print("UI fixture ready", flush=True)
    end = time.monotonic() + 1200
    while not stop.exists() and time.monotonic() < end:
        time.sleep(.2)
    if not stop.exists():
        raise RuntimeError("UI fixture timed out; inspect retained evidence")
    dump(run.evidence / "final-state.json", server.state())
    run.passed("real browser fixture completed; see output/playwright for interaction evidence")
    success = True
finally:
    run.finish(success)
