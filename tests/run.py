#!/usr/bin/env python3
"""Real Linux integration gates. Standard library only; keep evidence, release owned cache."""
import argparse
import concurrent.futures
import ctypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import random
import shutil
import signal
import socket
import struct
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import traceback
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("OSLAB_BIN", ROOT / "build/oslab"))
UNIT = Path(os.environ.get("OSLAB_UNIT", ROOT / "build/unit"))
SEED = 20261207

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def check(condition, message):
    if not condition:
        raise AssertionError(message)

def pixels(width, height, seed=None):
    seed = SEED if seed is None else seed
    return bytes((x * 17 + y * 29 + c * 61 + seed + (x // 31 ^ y // 29) * 13) % 256
                 for y in range(height) for x in range(width) for c in range(3))

def ppm(width, height, data):
    return f"P6\n{width} {height}\n255\n".encode() + data

def bmp(width, height, data):
    stride = (width * 3 + 3) & ~3
    out = bytearray(54 + stride * height)
    struct.pack_into("<2sIHHIIIIHHIIIIII", out, 0, b"BM", len(out), 0, 0, 54, 40, width, height, 1, 24, 0, stride * height, 0, 0, 0, 0)
    for y in range(height):
        for x in range(width):
            start = (y * width + x) * 3
            at = 54 + (height - 1 - y) * stride + x * 3
            out[at:at + 3] = data[start:start + 3][::-1]
    return bytes(out)

def reference(width, height, data, operation):
    if operation == "invert":
        return bytes(255 - v for v in data)
    if operation == "gray":
        out = bytearray(len(data))
        for i in range(0, len(data), 3):
            v = (299 * data[i] + 587 * data[i + 1] + 114 * data[i + 2] + 500) // 1000
            out[i:i + 3] = bytes([v, v, v])
        return bytes(out)
    # Independent two-pass convolution; no intermediate rounding. C++ uses 25 taps.
    kernel = (1, 4, 6, 4, 1)
    horizontal = [0] * len(data)
    for y in range(height):
        for x in range(width):
            for c in range(3):
                horizontal[(y * width + x) * 3 + c] = sum(
                    kernel[k] * data[(y * width + min(width - 1, max(0, x + k - 2))) * 3 + c] for k in range(5))
    out = bytearray(len(data))
    for y in range(height):
        for x in range(width):
            for c in range(3):
                total = sum(kernel[k] * horizontal[(min(height - 1, max(0, y + k - 2)) * width + x) * 3 + c] for k in range(5))
                out[(y * width + x) * 3 + c] = (total + 128) // 256
    return bytes(out)

class Run:
    def __init__(self, stage):
        # Validate required inputs before allocating any cache or evidence directory.
        binary_digest = hashlib.sha256(BIN.read_bytes()).hexdigest()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.evidence = ROOT / "evidence" / f"stage{stage}-{stamp}-{os.getpid()}"
        self.evidence.mkdir(parents=True)
        self.temp = Path(tempfile.mkdtemp(prefix=f"oslab-stage{stage}-", dir="/tmp")).resolve()
        self.processes = []
        self.manifest = {"node": platform.node(), "kernel": platform.release(), "seed": SEED,
                         "stage": stage, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                         "owned_temp": str(self.temp), "purpose": "rebuildable disk images, backup copies, unit fixtures",
                         "shm": "anonymous memfd only; no named /dev/shm paths", "shared_storage": [],
                         "formal_assets": "source, configs, inputs, outputs and logs retained in workspace evidence",
                         "commands": [], "status": "RUNNING"}
        self.manifest["binary"] = str(BIN)
        self.manifest["binary_sha256"] = binary_digest
        dump(self.evidence / "run.json", self.manifest)
        self.tests = []
        hashes = {}
        for folder in ("include", "src", "web", "tests", "third_party"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and path.suffix in (".c", ".cpp", ".h", ".js", ".html", ".css", ".py"):
                    hashes[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        dump(self.evidence / "source-sha256.json", hashes)

    def log(self, message):
        print(message, flush=True)
        with (self.evidence / "checks.log").open("a", encoding="utf-8") as f:
            f.write(message + "\n")

    def passed(self, name):
        self.tests.append(name)
        self.log("PASS " + name)

    def finish(self, success):
        shutdown_errors = []
        for server in reversed(self.processes):
            try:
                server.stop()
            except BaseException as error:
                shutdown_errors.append(str(error))
        success = success and not shutdown_errors
        self.manifest["status"] = "PASS" if success else "FAIL"
        self.manifest["shutdown_errors"] = shutdown_errors
        self.manifest["checks"] = self.tests
        self.manifest["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        dump(self.evidence / "run.json", self.manifest)
        if success:
            from cleanup_owned import no_dependencies
            # Only the explicitly registered, unique directory is eligible for cleanup.
            check(self.temp.parent == Path("/tmp") and self.temp.name.startswith("oslab-stage"), "cleanup root mismatch")
            check(not self.temp.is_symlink(), "cleanup root became a symlink")
            for proc in self.processes:
                check(proc.proc is None or proc.proc.poll() is not None, "server still active")
                for pid in proc.worker_pids:
                    proc.reap_orphan(pid)
                    check(not Path(f"/proc/{pid}").exists(), f"worker {pid} still alive at cleanup")
            no_dependencies(self.temp)
            allocated = sum(p.stat().st_blocks * 512 for p in self.temp.rglob("*") if p.is_file() and not p.is_symlink())
            logical = sum(p.stat().st_size for p in self.temp.rglob("*") if p.is_file() and not p.is_symlink())
            mount = subprocess.check_output(["stat", "-f", "-c", "%T", str(self.temp)], text=True).strip()
            shutil.rmtree(self.temp)
            cleanup = {"node": platform.node(), "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "path": str(self.temp),
                       "filesystem": mount, "logical_bytes_removed": logical,
                       "disk_bytes_released": 0 if mount == "tmpfs" else allocated,
                       "tmpfs_memory_bytes_released": allocated if mount == "tmpfs" else 0,
                       "anonymous_shm": "all worker processes reaped; mappings and memfd descriptors released",
                       "anonymous_shm_worker_slots_peak": max((p.workers for p in self.processes if p.ipc == "shm"), default=0),
                       "retained": "evidence inputs/outputs/logs/manifests required for reproduction", "dependencies_remaining": []}
            dump(self.evidence / "cleanup.json", cleanup)
            self.log(f"CLEANUP {self.temp}: {logical} logical bytes; {allocated} allocated bytes ({mount})")
        else:
            dump(self.evidence / "cleanup.json", {"status": "retained for diagnosis", "path": str(self.temp),
                                                 "reason": "failed validation; no active server remains", "trigger": "clean after fix is verified"})
        print("EVIDENCE " + str(self.evidence), flush=True)
        if shutdown_errors:
            raise AssertionError("; ".join(shutdown_errors))

class Server:
    def __init__(self, run, name="server", ipc="socket", workers=4, delay=0, timeout=5000, speculative=False, policy="priority", disk=None, disk_mb=128, aging_ms=1000, environment=None, group_tiles=4):
        self.run, self.name, self.proc = run, name, None
        self.disk = disk or run.temp / (name + ".img")
        self.ipc, self.workers, self.delay, self.timeout, self.speculative, self.policy = ipc, workers, delay, timeout, speculative, policy
        self.disk_mb,self.aging_ms,self.environment=disk_mb,aging_ms,environment or {}
        self.group_tiles=group_tiles
        self.worker_pids, self.tokens, self.log_files = set(), {}, []
        self.pool_checks = []
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        run.processes.append(self)

    def start(self):
        logfile = self.run.evidence / f"{self.name}-{len(self.log_files)}.log"
        self.log_files.append(logfile)
        command = [str(BIN), "--disk", str(self.disk), "--disk-mb", str(self.disk_mb), "--web", str(ROOT / "web"),
                   "--port", str(self.port), "--workers", str(self.workers), "--delay", str(self.delay),
                   "--timeout", str(self.timeout), "--ipc", self.ipc, "--policy", self.policy, "--cache", "16", "--aging-ms",str(self.aging_ms),"--group-tiles",str(self.group_tiles)]
        if self.speculative:
            command.append("--speculative")
        self.run.manifest["commands"].append(command)
        if self.environment:self.run.manifest.setdefault('test_environments',[]).append(dict(self.environment))
        dump(self.run.evidence / "run.json", self.run.manifest)
        with logfile.open("wb") as output:
            self.proc = subprocess.Popen(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
                                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",**self.environment})
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise AssertionError("server exited: " + logfile.read_text())
            try:
                if self.request("GET", "/api/health", raw=False)[0] == 200:
                    break
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(.05)
        else:
            raise AssertionError("server startup timed out")
        self.tokens.clear()
        for user in ("alice", "bob", "admin"):
            code, result = self.request("POST", "/api/login", body=urllib.parse.urlencode({"user": user, "password": user + "123"}).encode())
            check(code == 200, "login failed")
            self.tokens[user] = result["token"]
        self.state()
        return self

    def request(self, method, path, user=None, body=None, raw=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Authorization": "Bearer " + self.tokens[user]} if user else {}
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse(); data = response.read(); code = response.status
            return code, data if raw else json.loads(data)
        finally:
            conn.close()

    def state(self, user="admin"):
        code, result = self.request("GET", "/api/state", user)
        check(code == 200, "state fetch failed")
        self.worker_pids.update(w["pid"] for w in result["workers"])
        return result

    def job(self, width, height, operation="gray", user="alice", priority="normal", seed=None):
        seed = SEED if seed is None else seed
        data = pixels(width, height, seed)
        code, result = self.request("POST", f"/api/jobs?op={operation}&priority={priority}", user, ppm(width, height, data))
        check(code == 201, f"job submission failed: {result}")
        job = {"id": result["job"], "width": width, "height": height, "operation": operation, "user": user, "priority": priority, "seed": seed}
        (self.run.evidence / f"{self.name}-job{job['id']}-input.ppm").write_bytes(ppm(width, height, data))
        return job

    def wait(self, ids, timeout=90):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            state = self.state()
            selected = [j for j in state["jobs"] if j["id"] in ids]
            check(not any(j["status"] == "FAILED" for j in selected), f"job failed: {selected}")
            if len(selected) == len(ids) and all(j["status"] == "COMPLETED" for j in selected):
                if not any(j["status"] == "RUNNING" for j in state["jobs"]):
                    return self.assert_pool_stable()
                return state
            time.sleep(.03)
        raise AssertionError("job completion timed out")

    def assert_pool_stable(self, timeout=5):
        """Cross-check the real kernel child set against the API after work settles."""
        parent = self.proc.pid
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            state = self.state()
            api_pids = {w["pid"] for w in state["workers"]}
            try:
                children = {int(p) for p in Path(f"/proc/{parent}/task/{parent}/children").read_text().split()}
                self.worker_pids.update(children)
                process_states = {}
                for pid in children:
                    fields = {}
                    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                        if ":" in line:
                            key, value = line.split(":", 1); fields[key] = value.strip()
                    process_states[str(pid)] = {"state": fields["State"].split()[0], "parent": int(fields["PPid"])}
            except FileNotFoundError:
                time.sleep(.02)
                continue
            last = {"server_pid": parent, "kernel_children": sorted(children), "api_workers": sorted(api_pids),
                    "kernel_states": process_states, "settle_timeout_seconds": timeout}
            if children == api_pids and len(children) == self.workers and all(
                    p["state"] != "Z" and p["parent"] == parent for p in process_states.values()) and all(
                    w["state"] == "IDLE" for w in state["workers"]):
                self.pool_checks.append(last)
                dump(self.run.evidence / f"{self.name}-process-tree.json", self.pool_checks)
                return state
            time.sleep(.02)
        raise AssertionError("kernel process tree did not settle: " + json.dumps(last))

    def verify(self, job):
        data = pixels(job["width"], job["height"], job["seed"])
        expected = bmp(job["width"], job["height"], reference(job["width"], job["height"], data, job["operation"]))
        code, actual = self.request("GET", f"/api/result?job={job['id']}", job["user"], raw=True)
        check(code == 200, "download failed")
        target = self.run.evidence / f"{self.name}-job{job['id']}"
        target.with_suffix(".bmp").write_bytes(actual)
        target.with_suffix(".reference.bmp").write_bytes(expected)
        sha = hashlib.sha256(actual).hexdigest()
        check(actual == expected, f"serial reference mismatch in job {job['id']}")
        dump(target.with_suffix(".verification.json"), {**job, "max_pixel_diff": 0, "sha256": sha,
                                                       "reference_sha256": hashlib.sha256(expected).hexdigest(), "match": True})
        self.run.log(f"VERIFY {self.name}/job{job['id']}: Max Pixel Diff = 0; SHA-256 Match {sha}")
        return actual

    @staticmethod
    def reap_orphan(pid):
        try:
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass

    def stop(self, crash=False):
        failure = None
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.worker_pids.update(int(p) for p in Path(
                    f"/proc/{self.proc.pid}/task/{self.proc.pid}/children").read_text().split())
            except FileNotFoundError:
                pass
            self.proc.send_signal(signal.SIGKILL if crash else signal.SIGTERM)
            try:
                result = self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill(); self.proc.wait(); result = -signal.SIGKILL
                failure = "server exceeded graceful shutdown timeout"
            if not crash and result != 0:
                failure = f"server shutdown status {result}"
        end = time.monotonic() + 5
        while time.monotonic() < end:
            for pid in self.worker_pids:
                self.reap_orphan(pid)
            if not any(Path(f"/proc/{pid}").exists() for pid in self.worker_pids):
                break
            time.sleep(.03)
        for path in self.log_files:
            log = path.read_text(errors="replace")
            if any(marker in log for marker in ("ERROR: AddressSanitizer", "runtime error:", "LeakSanitizer:")):
                failure = "sanitizer error in " + str(path)
        if failure:
            raise AssertionError(failure)

def basic(run):
    s = Server(run, "required", delay=180).start()
    check(s.request("GET", "/api/state")[0] == 401, "anonymous access allowed")
    check(s.request("POST", "/api/login", body=b"user=alice&password=wrong")[0] == 403, "bad password accepted")
    check(s.request("GET", "/api/fs/check", "alice")[0] == 403, "regular user can run administrator action")
    low = s.job(769, 513, "gray")
    state = s.state(); busy = [w for w in state["workers"] if w["state"] == "BUSY"]
    check(len(busy) == 4 and len({w["pid"] for w in busy}) == 4, "four real busy workers not observed")
    for worker in busy[:2]:
        check(Path(f"/proc/{worker['pid']}/cmdline").read_bytes().find(b"--worker") >= 0, "worker is not a real process")
        os.kill(worker["pid"], signal.SIGKILL)
    high = s.job(259, 257, "blur", "bob", "high")
    state = s.wait({low["id"], high["id"]})
    dump(run.evidence / "required-state.json", state)
    check(sum(t["retries"] for j in state["jobs"] for t in j["tiles"]) >= 2, "killed tiles were not retried")
    for job in state["jobs"]:
        check(job["done"] == job["total"], "completion count wrong")
        for tile in job["tiles"]:
            check(sum(a["outcome"] == "COMMITTED" for a in tile["attempts"]) == 1, "tile contributed more or less than once")
    events = state["events"]
    submitted = next(e["sequence"] for e in events if e["action"] == "JOB_SUBMITTED" and e["job"] == high["id"])
    high_dispatches = [e["sequence"] for e in events if e["action"] == "DISPATCH" and e["job"] == high["id"]]
    check(high_dispatches, "high-priority dispatch missing")
    check(not any(e["action"] == "DISPATCH" and e["job"] == low["id"] and submitted < e["sequence"] < max(high_dispatches) for e in events), "normal tile dispatched while high queue was nonempty")
    check(all(j["owner"] == "alice" for j in s.state("alice")["jobs"]), "user job isolation failed")
    check(s.request("GET", f"/api/result?job={low['id']}", "bob", raw=True)[0] == 403, "cross-user download allowed")
    check(s.request("POST", "/api/kill?pid=1", "alice", b"")[0] == 403, "non-admin kill allowed")
    check(s.request("POST", "/api/jobs?op=blur", "alice", b"invalid")[0] == 400, "invalid image accepted")
    before = {job["id"]: s.verify(job) for job in (low, high)}
    code, fsck = s.request("GET", "/api/fs/check", "admin")
    check(code == 200 and fsck["ok"], "required fsck failed")
    dump(run.evidence / "required-fsck.json", fsck)
    # HTTP framing: duplicated length must be rejected, never ambiguously parsed.
    with socket.create_connection(("127.0.0.1", s.port), 3) as sock:
        sock.sendall(b"POST /api/login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\nContent-Length: 1\r\n\r\n")
        check(b" 400 " in sock.recv(4096), "duplicate Content-Length accepted")
    s.stop();s.start()
    for job in (low, high):
        check(s.verify(job) == before[job["id"]], "graceful restart changed result")
    state = s.state()
    for w in state["workers"]:
        check(Path(f"/proc/{w['pid']}/status").read_text().split("State:")[1].lstrip()[0] != "Z", "zombie worker")
    s.stop()
    run.passed("Stage 1: two users, four real processes, priority/FIFO, two external SIGKILL recoveries, exact independent references, authorization, HTTP framing, persistence, fsck, no zombies")

def extensions(run):
    s = Server(run, "extensions", delay=100).start()
    job = s.job(769, 513, "invert")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        state = s.state(); j = state["jobs"][0]
        if 0 < j["done"] < j["total"]:
            break
        time.sleep(.02)
    else:
        raise AssertionError("did not observe partial progress for server crash")
    committed = {t["id"] for t in j["tiles"] if t["state"] == "COMPLETED"}
    dump(run.evidence / "before-server-crash.json", state)
    s.stop(crash=True);s.start()
    state = s.wait({job["id"]});j = state["jobs"][0]
    for t in j["tiles"]:
        if t["id"] in committed:
            check(len(t["attempts"]) == 1, "committed tile recomputed after restart")
    expected = s.verify(job)
    dump(run.evidence / "after-server-recovery.json", state)
    check(s.request("POST", "/api/backup", "admin", b"")[0] == 200, "backup API failed")
    extra = s.job(131, 129, "gray", "bob")
    s.wait({extra["id"]})
    check(s.request("POST", "/api/restore", "admin", b"")[0] == 200, "restore API failed")
    check(extra["id"] not in {j["id"] for j in s.state()["jobs"]}, "post-backup job retained after restore")
    check(s.verify(job) == expected, "restored image differs")
    check(s.request("GET", "/api/fs/check", "admin")[1]["ok"], "restored fsck failed")
    xray = s.request("GET", "/api/fs/xray", "admin")[1]
    check(len(xray["blocks"]) == 32768 and xray["data_start"] == 199, "xray layout mismatch")
    dump(run.evidence / "xray-summary.json", {"blocks": len(xray["blocks"]), "files": xray["files"]})
    s.stop()
    run.passed("Stage 2: server crash resumes missing tiles only, consistent backup/restore preserves SHA-256, restored fsck and disk mapping")

def confirmed_kill(server, rng, excluded):
    """Count a kill only after proving the exact busy attempt stopped, exited and requeued."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        candidates = [w for w in server.state()['workers'] if w['state'] == 'BUSY' and w['pid'] not in excluded]
        if not candidates:
            time.sleep(.01)
            continue
        target = rng.choice(candidates)
        pid = target['pid']
        try:
            os.kill(pid, signal.SIGSTOP)
            stopped = False
            for _ in range(50):
                status = Path(f'/proc/{pid}/status').read_text()
                if status.split('State:')[1].lstrip()[0] == 'T':
                    stopped = True
                    break
                time.sleep(.001)
            current = server.state()
            observed = next((w for w in current['workers'] if w['pid'] == pid), None)
            if not stopped or observed != target:
                os.kill(pid, signal.SIGCONT)
                continue
            tile = next(j for j in current['jobs'] if j['id'] == target['job'])['tiles'][target['tile']]
            check(any(a['id'] == target['attempt'] and a['outcome'] == 'RUNNING' for a in tile['attempts']), 'frozen attempt is not running')
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            continue
        for _ in range(500):
            state = server.state()
            matching = [e for e in state['events'] if e['job'] == target['job'] and e['tile'] == target['tile'] and e['attempt'] == target['attempt'] and e['pid'] == pid]
            exits = [e for e in matching if e['action'].startswith('WORKER_EXIT_')]
            requeues = [e for e in matching if e['action'] == 'REQUEUED']
            if not Path(f'/proc/{pid}').exists() and exits and requeues:
                return {'target': target, 'kernel_stopped_state': status, 'confirmed_busy_worker': observed,
                        'exit_event': exits[-1], 'requeue_event': requeues[-1], 'kernel_pid_gone': True}
            time.sleep(.01)
        raise AssertionError(f'kill did not produce a confirmed exit/requeue: {target}')
    raise AssertionError('no busy worker could be frozen for a confirmed kill')


def resilience(run, chaos=False):
    for ipc in ("socket", "shm"):
        s = Server(run, "resilience-" + ipc, ipc=ipc, delay=200 if chaos else 100, timeout=1200, speculative=not chaos).start()
        jobs = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(s.job, 385 + (i % 2) * 128, 259, ("gray", "invert", "blur")[i % 3],
                                   ("alice", "bob", "admin")[i % 3], "high" if i % 2 else "normal", SEED + i)
                       for i in range(8 if chaos else 3)]
            for future in futures:
                jobs.append(future.result())
        state = s.state();busy = [w for w in state["workers"] if w["state"] == "BUSY"]
        check(len(busy) >= 2, "no workers available for fault injection")
        os.kill(busy[0]["pid"], signal.SIGSTOP)
        faults = []
        if chaos:
            rng = random.Random(SEED)
            for _ in range(10):
                faults.append(confirmed_kill(s, rng, {busy[0]['pid']}))
                dump(run.evidence / f'confirmed-kills-{ipc}.json', faults)
            s.stop(crash=True);s.start()
        else:
            os.kill(busy[1]["pid"], signal.SIGKILL)
        state = s.wait({j["id"] for j in jobs}, timeout=120)
        dump(run.evidence / f"resilience-{ipc}-state.json", state)
        for job in jobs:
            s.verify(job)
        for job in state["jobs"]:
            for t in job["tiles"]:
                check(sum(a["outcome"] == "COMMITTED" for a in t["attempts"]) == 1, "duplicate durable result")
        for fault in faults:
            target = fault['target']
            tile = next(j for j in state['jobs'] if j['id'] == target['job'])['tiles'][target['tile']]
            old = next(a for a in tile['attempts'] if a['id'] == target['attempt'])
            check(old['outcome'] != 'COMMITTED', 'killed attempt committed')
            later = [a for a in tile['attempts'] if a['id'] > target['attempt']]
            check(later and any(a['outcome'] == 'COMMITTED' for a in later), 'killed tile was not redispatched and committed')
            fault['final_attempts'] = tile['attempts']
        if faults:
            dump(run.evidence / f'confirmed-kills-{ipc}.json', faults)
        if not chaos:
            outcomes = [a["outcome"] for j in state["jobs"] for t in j["tiles"] for a in t["attempts"]]
            check(any(x in outcomes for x in ("TIMEOUT", "SUPERSEDED")), "STOP not recovered by watchdog/speculation")
            # Isolate the speculation path: one stopped tile and three idle workers.
            probe = s.job(127, 125, "blur", "alice")
            busy = [w for w in s.state()["workers"] if w["job"] == probe["id"] and w["state"] == "BUSY"]
            check(len(busy) == 1, "single-tile speculation probe not running")
            os.kill(busy[0]["pid"], signal.SIGSTOP)
            state = s.wait({probe["id"]})
            check(any(e["action"] == "SPECULATIVE_DISPATCH" and e["job"] == probe["id"] for e in state["events"]), "speculative attempt did not start")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                state = s.state()
                tile = next(j for j in state["jobs"] if j["id"] == probe["id"])["tiles"][0]
                if any(a["outcome"] == "SUPERSEDED" for a in tile["attempts"]):
                    break
                time.sleep(.02)
            check(len(tile["attempts"]) == 2 and sum(a["outcome"] == "COMMITTED" for a in tile["attempts"]) == 1 and any(a["outcome"] == "SUPERSEDED" for a in tile["attempts"]), "first-result-wins speculation history invalid")
            s.verify(probe)
            dump(run.evidence / f"speculation-{ipc}-state.json", state)
        check(s.request("GET", "/api/fs/check", "admin")[1]["ok"], "chaos fsck failed")
        s.stop()
        run.passed(f"Stage 3 {ipc}: {'8 jobs / 10 worker kills / server crash' if chaos else 'SIGSTOP + SIGKILL'}; independent pixel/SHA-256 verification, exactly-once contribution, fsck")

def main():
    global SEED
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("1", "2", "3", "all"), default="all")
    parser.add_argument("--skip-unit", action="store_true")
    parser.add_argument("--chaos", action="store_true")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    SEED = args.seed
    # Own/reap orphaned workers after deliberate server crashes in this test process.
    check(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot enable test subreaper")
    run = Run(args.stage + ("-chaos" if args.chaos else ""))
    success = False
    try:
        if not args.skip_unit:
            run.manifest['unit_binary_sha256']=hashlib.sha256(UNIT.read_bytes()).hexdigest()
            run.manifest["commands"].append([str(UNIT), str(run.temp / "unit")])
            result = subprocess.run([str(UNIT), str(run.temp / "unit")], cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            (run.evidence / "unit.log").write_text(result.stdout)
            check(result.returncode == 0, result.stdout)
            run.passed("filesystem/image/scheduler unit gates")
            protocol_command = [sys.executable, str(ROOT / "tests/protocol_gate.py"), str(BIN)]
            run.manifest["commands"].append(protocol_command)
            dump(run.evidence / "run.json", run.manifest)
            result = subprocess.run(protocol_command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            (run.evidence / "protocol.log").write_text(result.stdout)
            check(result.returncode == 0, result.stdout)
            run.passed("real worker framing and malformed-input gates")
        if args.chaos:
            resilience(run, True)
        else:
            if args.stage in ("1", "all"): basic(run)
            if args.stage in ("2", "all"): extensions(run)
            if args.stage in ("3", "all"): resilience(run)
        success = True
    except BaseException:
        (run.evidence / "failure.log").write_text(traceback.format_exc())
        raise
    finally:
        run.finish(success)

if __name__ == "__main__":
    main()
