# Stage 0 contracts

Core: C++17, Linux, one poll-based server process owns storage and mutable job state.
Workers are separate fork/exec processes. Each slot has a framed socket and optionally
an anonymous shared-memory mapping inherited through exec. No worker opens disk.img.
HTTP connections and IPC use nonblocking buffered I/O in the server.

## Storage

Default: 64 MiB, 4 KiB blocks, 2,048 128-byte inodes (not 4,096).
Blocks 0/1/2: superblock, block bitmap, inode bitmap. 3–66: inode table.
67–198: checksummed redo journal. 199 onward: data and indirect blocks.
Bitmap bit 1 means used. Inode 0 is root. Direct[10], single and double indirect.
All file replacements use copy-on-write data followed by a durable metadata journal
transaction. No promise of crash atomicity is based solely on a rename function name.
The process takes an exclusive flock. One recursive filesystem mutex protects both
filesystem state and the private block cache; there is no second cache mutex.
Ordinary allocations retain 16 blocks; explicit same-size or smaller metadata writes
may use them. Deletion needs no free blocks: retained directory pages are journaled.
Released blocks cannot be reused within the current transaction. Rollback discards
cached free blocks. JNL2 stores only changed pages and supports JNL1 replay.
Metadata dirty pages are registered at mutation sites and absorbed by physical block
number; commit examines only registered pages. In-place directory pages remain in a
transaction-owned map rather than dirty LRU entries until the journal is committed.

## Job, tile, attempt

Job owns immutable operation/grid/source. Tile completion occurs after a valid result
is durably stored; counters count committed tiles, never attempts. Attempts have unique
increasing IDs per tile, PID, boot-tagged start/end times and an outcome. Active attempt
IDs form a set, allowing speculative work. First durable commit wins; all other results
are rejected. Failures preserve committed tiles and requeue at the original priority.
Dispatch itself is volatile. A durable startup/restore epoch prevents attempt ID reuse;
the tile payload and its completion metadata are one atomic batch. Admission reserves
all active jobs' future block/inode needs, including metadata COW copies. No accepted
job is allowed to consume another active job's calculated completion budget.

OSJOB3 records UTC Unix milliseconds, boot-local monotonic milliseconds and the
kernel boot UUID for each observed time. API `submitted`, `completed`, `start`,
`end` and event `time` use UTC; duration fields are nullable and computed only
within the same boot from monotonic values. Cross-boot totals and interrupted
attempt ends are unknown. OSJOB2 monotonic values remain readable in forensic
fields, without guessed UTC dates or durations. Watchdogs, scheduling, connection
timeouts and session expiry continue to use the live monotonic clock.

## Images and IPC

RGB8, row-major, no padding internally. BMP/PPM codec in C++; browser decodes common
upload formats and sends PPM. Results are lossless BMP. Blur: integer separable-equivalent
5x5 kernel [1,4,6,4,1], normalization 256, clamp-to-edge halo radius 2.
IPC header is 64 bytes, versioned, native little-endian, bounded lengths and CRC32.
Both directions tolerate short I/O, EINTR and process exits. Demo delay is configurable;
benchmarks always set it to zero.

## Stage gates

0. Header ABI and layout compile with warnings as errors.
1. FS unit checks incl. ENOSPC, indirect addressing, persistence; scheduler order;
   pixel-exact serial comparison; two users, four processes, external SIGKILL recovery;
   real UI data, permissions and graceful restart.
2. Cache trace comparison; consistent backup/restore; server crash resumption;
   controlled scheduling experiments.
3. fsck/X-ray, socket/shared-memory parity, watchdog/speculation, repeated chaos,
   ASan/UBSan, no zombies, resource cleanup.
4. English runbook/report/slides and reproducible evidence matching actual behavior.
   Course report and slides remain deferred at the user's request; this is not a
   completed course-submission gate.


## 2026-12-09 additions

Validated results are volatile until per-job group commit returns successfully.
Workers remain busy while awaiting commit. Group size defaults to four, with a 2 ms
merge window checked by the event loop; size one is the per-tile control. Terminal
jobs can be atomically deleted by their owner/admin using `remove_tree`, including
at zero free blocks. Active jobs and jobs with busy workers cannot be deleted.
New format intents support restart after interrupted mkfs. Arbitrary corrupt images
are rejected without automatic reformatting. PNG/JPEG are decoded natively through
the pinned third-party header; outputs and internal pixel contracts remain RGB8/BMP.
