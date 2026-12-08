# Implementation and solidity checks

验收记录统一入口：[ACCEPTANCE.md](ACCEPTANCE.md)。开发侧记录与独立补充验收分别标明版本和范围。

## Acceptance audit correction — 2026-12-08

Historical PASS labels below refer to the executed test cases, not exhaustive final
acceptance. A review found that the old mid-allocation ENOSPC case stopped at a size
precheck, and the zombie assertion only inspected current API worker PIDs. Both test
gaps were corrected and the ASan/UBSan functional suite rerun successfully. Full
coverage limits and new evidence are recorded in
[`ACCEPTANCE.md`](ACCEPTANCE.md).

The boundary-fix acceptance below now covers 16 filesystem crash windows, three chaos
seeds, confirmed fault/requeue chains, deterministic invalid server replies and the
HTTP allocation-failure stages. Long-duration soak, physical power loss and hardware
I/O failure remain outside the executed coverage.

## Boundary fixes and strengthened acceptance — 2026-12-08

Status: PASS for the finite cases explicitly listed in the acceptance audit.
The course report is still deferred. Historical evidence and figures were preserved.

- Reproduced both original bugs with the old binary: literal free=0 deletion fails;
  ENOSPC leaves 63 free blocks in the cache. Retained a valid old full-disk fixture.
- Implemented a 16-block reserve plus whole-job/active-job capacity admission;
  deletion journals directory shrink without allocating. Rollback purges free cached
  blocks. Atomic batches quarantine released blocks until commit.
- Sparse JNL2 records and combined tile/checkpoint transactions replace full-table
  journal writes and per-dispatch saves. A durable attempt epoch prevents ID reuse.
- Release full-path 4K gray, 4 workers, cache 16, delay 0, client generation excluded:
  old single sample 4,371.2 ms; new socket three samples 1,082.7 / 1,076.9 / 1,088.6 ms.
  Each new run: 514 transactions, 2,544 journal records, 2,570 barriers, identical SHA-256.
  WSL2 temporary images are on tmpfs; these are not physical-disk latency measurements.
  shm mean is about 1,103 ms, so this workload does not establish a shm speed advantage.
- Replaced cache thrashing trace with fixed locality: 4/8/16/32 blocks yield
  66.19/80.07/91.45/98.53% hits. Aging threshold 120 ms actually bypasses high-priority
  work 144 times in each of three runs; normal mean turnaround 506.3 → 361.5 ms.
- Real Edge checks: 6,083/6,083 owned blocks highlighted, zero mismatches; overview
  clears gold; each completed 4K selection fetches one BMP, no tile/source requests.
  Completion cancels six deliberately held tile requests and fetches one result.
  At 390 px viewport, document width is 390 px; no browser runtime errors.
- ASan/UBSan full regression and boundary HTTP suite pass. Three seeds × two IPCs ×
  eight jobs = 48 bit-exact results; all 60 worker kills have causal receipts and
  stable real kernel process-tree checks. Additional 651-entry directory tests cover
  journaled compaction, the single-to-direct transition, remount and full reclamation.

Evidence index and precise limitations:
[`ACCEPTANCE.md`](ACCEPTANCE.md).

No stage is passed solely on source inspection. Commands, outcomes, limitations and
evidence paths are recorded below as validation is completed.

## Requirements recheck and failed-mount fix — 2026-12-08

Current acceptance index: `evidence/strict-requirements-acceptance-20261208.json`.
The original scanned guide was visually reviewed, then clauses 2.1–2.6 were mapped
to fresh runs against matching production fingerprints. The course report remains deferred.
Found and fixed continued reads/fsck/sync and late mutation after a poisoned commit;
operational APIs now reject immediately and destruction does not flush that mount.
Release/ASan each passed 27 EIO cuts. Release syscall matrices passed 942 commit cuts
and 510 interrupted-replay cuts, including indexed parent directories at literal free=0.
The independent metadata oracle covered all 67 pages and 2048 inode slots under cold
remounts; eight malformed journals were rejected without image changes. Full ASan
integration, current browser checks and four-policy/cache experiments passed. The
receipt independently rechecks 40 saved outputs and the 20 confirmed worker kills.

## Incremental log refinement — 2026-12-08

The requested xv6 log-absorption review found one remaining inefficiency: tail unlink
staged every retained directory/index page. A new regression failed on that version
(`stagefs-boundaries-20261208-115603-365`). Metadata mutations now mark a deduplicated
physical-page set directly; commit serializes only those candidates, rather than
comparing all 67 pages. In-place directory logging omits unchanged pages and keeps
transaction-owned copies outside LRU write-back.

The tail-unlink regression now logs 5 changed pages for an 11-page directory with a
single-indirect index. A batch that updates the same inode page repeatedly produces
4 distinct metadata records and preserves its final values after remount. Literal
free=0 deletion is additionally checked with cache capacities 0, 1 and 64; directory
compaction uses cache=1 and is remounted with cache=0. These additions check that
transaction staging remains independent of cache eviction.

The current release HTTP boundary suite and 4K measurements pass at
`stageboundary-patches-20261208-115826-514`: socket 1,078.8 / 1,042.5 / 1,046.1 ms,
shm 1,057.5 / 1,032.9 / 1,043.7 ms. Each still uses 514 transactions and 2,544 journal
records with the same exact output hash. These measurements retain the tmpfs/WSL2
scope stated above; the small timing difference from the earlier sparse version
does not establish an additional speedup.

The implementation mapping to the upstream xv6 source is in
[`ARCHITECTURE.md`](ARCHITECTURE.md#durable-file-replacement). Updated sanitizer and
resource evidence is appended to the acceptance audit after each gate completes.

Current-version gates completed: normal FS tests at
`stagefs-boundaries-20261208-115924-505`; full ASan/UBSan suite at
`stageall-20261208-115926-528`; current-version socket/shm chaos at seed 20261208,
16 exact outputs and 20 confirmed kills, at `stageall-chaos-20261208-115943-357`.
The previous three-seed measurements remain historical evidence of their own binary.
Failed tail-unlink reproduction retains FAIL plus a verified resolution. Its temporary
cache was already absent at closure; no unobserved release quantity is claimed.

## Stage 0 — interface and engineering skeleton

Status: PASS. `make contracts` executed in Ubuntu / WSL2 on 2026-12-07.
Strict C++17 compilation with `-Wall -Wextra -Wpedantic -Werror` succeeded.
Static assertions verify IPC frame size, inode size/count and fixed journal/data offsets.
Review fixed the original inode capacity ambiguity and defined multi-attempt acceptance.

## Stage 1 — required functionality

Status: PASS. Unit gates and real Linux integration gates passed.

- Storage: direct/single/double indirect I/O, allocation failure rollback, exclusive
  image ownership, thread safety, durable journal replay, deletion/reclamation.
- Integration: Alice/Bob concurrent jobs, four observed Linux PIDs, two external
  SIGKILLs, original-priority recovery, exactly one commit per tile, no zombies,
  graceful restart and unchanged downloaded bytes.
- Independent Python reference (two-pass blur vs C++ 25-tap blur): zero pixel error
  and identical SHA-256 for gray and blur outputs.
- Permissions: anonymous requests, cross-user downloads and regular-user admin
  requests rejected. Duplicate HTTP Content-Length and malformed image rejected.
- Browser: real submission, administrator kill, retry history, keyboard tile selection,
  download, fsck, disk view; 1560px and 390px layouts inspected. Mobile document width
  equals viewport width (390). Zero browser errors after favicon fix/reload.
- Review fixes: display actual running configuration, preserve completed Gantt lanes,
  retain historical completion timestamps on restart.
- Evidence: `evidence/unit-stage1.log`, `evidence/stage1-20261207-222846-377/`,
  `evidence/stage1-ui-*/`, `output/playwright/stage1-*.png`.
- Temporary Linux disk images cleaned by the owning run; evidence and sources kept.

## Stage 2 — four optional extensions

Status: PASS. `tests/run.py --stage 2 --skip-unit` and `tests/benchmarks.py` passed.

- Server killed after partial progress; previously committed tiles were retained,
  only missing tiles dispatched after restart; final independent-reference hash matched.
- Backup/restore removed a post-backup job and preserved all backed-up output bytes;
  corrupted backups rejected without changing the live image. Restored fsck passed.
- Fixed cold-cache trace, capacities 0/4/8/16/32/64/128: hit rates 0%, 48.96%,
  48.96%, 86.46%, 86.46%, 86.46%, 86.46%. Counts retained, not inferred from timing.
- Same four-job input sequence, four workers, no demo delay, three runs per policy.
  High-priority first-dispatch waits: priority 10.0ms, FCFS 160.5ms, aging 9.67ms,
  fair 22.0ms. Normal turnaround: 347.5/262.5/348.0/342.5ms respectively.
- Limits: the cache trace is a controlled repeated-file workload, not a claim about
  halo-read locality. Short scheduling runs do not reach the 1s aging threshold;
  threshold behavior is separately exercised by the scheduler unit gate.
- Evidence: `evidence/stage2-20261207-223636-366/` and
  `evidence/stage2-benchmarks-20261207-223839-357/` (CSV, raw state, parameters).
- All temporary images/backups for these runs were released and cleanup audited.

## Stage 3 — observability, IPC and resilience

Status: PASS. Socket and memfd/shared-memory transports passed SIGSTOP/SIGKILL gates.
Separate ASan/UBSan builds passed all unit/integration gates and a chaos run for each
transport: 8 concurrent jobs, 10 random worker SIGKILLs, and one server crash/restart.
All 16 chaos output files exactly matched independent Python references; each tile
had one durable contribution. No sanitizer diagnostics or failed fsck were observed.
The original zombie assertion was limited to listed workers and final tracked-process
cleanup; the 2026-12-08 audit strengthens it with real kernel child-set assertions.

4K blur transport measurements: socket and shared memory, 1/2/4/8 workers, three
samples each. Every stitched image matched serial processing. Socket transferred
51,351,840 pixel bytes; shared memory transferred no pixel bytes through sockets.
strace read/write counts: 4,107 vs 2,065 in the four-worker transport workload.
These counts do not measure kernel copy time directly. User-space copies remain.

Separate full HTTP/storage-path 4K grayscale runs: socket 5,792.8ms, SHM 5,784.2ms,
with identical SHA-256. This is a single full-path sample per engine, not proof of a
performance advantage. Three-sample transport timing records are retained separately.

Evidence: `evidence/stage3-20261207-223913-365/`,
`evidence/stage3-ipc-metrics-20261207-224115-374/`,
`evidence/stageall-20261207-224229-748/`,
`evidence/stageall-chaos-20261207-224244-893/`.
Registered temporary disk copies were removed after results persisted and processes
ended. Anonymous mappings/memfds ended with their workers; cleanup receipts retained.

Final targeted ASan/UBSan check additionally isolated speculation: one stopped tile,
three idle workers, a real second attempt, one COMMITTED result and one SUPERSEDED
attempt. Both transports passed and produced the same independent-reference hash.
Evidence: `evidence/stage3-20261207-230004-374/`.

## Stage 4 — delivery and presentation

Report preparation deferred at the user's explicit request. No report has been authored.
Developer delivery includes working source, `README.md`, Windows launcher,
`docs/RUNBOOK_EN.md`, reproducible test/benchmark commands and the evidence archive.
Final source review and regression checks: PASS.

- Final formatted source passed strict compilation and the complete normal regression
  (`evidence/stageall-20261207-225139-536/`).
- Real worker IPC gate passed 7-byte input fragments, 11-byte result reads, wrong CRC,
  oversized lengths, invalid dimensions/operation/transport and truncated payloads.
  The gate also passed ASan/UBSan (`evidence/stage1-20261207-225358-373/`).
- Fresh cache benchmark no longer depends on a historical unit log. The Makefile's
  chaos entry builds its own test dependency. Runner shutdown now visits every owned
  process even if one shutdown or sanitizer check reports a failure.
- Actual `start.ps1 -Port 8089 -Delay 0 -Ipc shm -Disk tmp/launcher-probe/disk.img`
  built and started the Linux service. Windows localhost access returned ready/four
  workers. Graceful termination and the probe-image cleanup passed.
  Evidence: `evidence/launcher-probe.json`.
- Browser previews and quantitative PNG/SVG plots were visually inspected. Plot
  generator and source CSVs are retained under `tests/` and `evidence/`.
- `evidence/final-audit.json` records final source fingerprints and verifies no active
  project process, named shared-memory asset or registered temporary run directory.
- No report or slide deck was authored after the user's request to defer report work.
