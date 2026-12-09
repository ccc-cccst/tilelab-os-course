# Implemented architecture and invariants

## Data path

```mermaid
flowchart LR
    Browser[Browser or CLI client] --> HTTP[Nonblocking HTTP server]
    HTTP --> Auth[Session and owner checks]
    Auth --> Jobs[Job and tile records]
    Jobs --> Queue[Priority / FCFS / Aging / Fair queue]
    Queue --> Dispatch[Idle worker dispatcher]
    Dispatch --> IPC[Versioned socket frames or memfd payloads]
    IPC --> Workers[Independent fork and exec workers]
    Workers --> Commit[Length, identity and CRC validation]
    Commit --> FS[Custom inode filesystem]
    FS --> Cache[Private LRU data-block cache]
    Cache --> Disk[Disk image and redo journal]
    Commit --> State[Real state, attempts and events]
    State --> Browser
```

The server alone owns the disk image and in-memory job state. It handles multiple
clients through poll rather than creating a client thread for every connection.
Workers hold no storage metadata, cache or application session state. A filesystem
mutex also serializes the public API when unit checks call it from several threads.

## Tile lifecycle

```mermaid
stateDiagram-v2
    [*] --> Waiting: Job accepted and source persisted
    Waiting --> Running: Dispatch unique attempt to idle PID
    Running --> Waiting: Last active attempt exits or times out
    Running --> Running: Speculative attempt starts
    Running --> Completed: Valid result durably committed
    Completed --> [*]: All tiles saved and final image persisted
```

Each tile keeps a set of active attempt IDs. The first valid, durable result changes
its state to COMPLETED and increments the job count once. Other active attempts become
superseded and the server reaps their processes. No late result can replace the winner.
Normal scheduling never preempts a running tile. Failure requeues use the job's
original priority and append to that priority's dispatch order.

## Durable file replacement

1. Allocate unused blocks for the new data and indirect indexes. Do not reuse the
   old file's blocks while preparing its replacement.
2. Write and flush new data. Build updated inodes, allocation bitmaps and superblock.
3. Persist the journal records, then their checksummed commit header.
4. Apply the home metadata, flush it, then clear the journal header.
5. On mount, replay a committed journal before loading inodes and checking consistency.

JNL2 marks physical metadata pages at each bitmap/inode modification. Commit serializes
only that deduplicated set and filters pages equal to their committed shadow; it no
longer compares all 67 metadata pages. Creation/growth uses COW directory data.
Deletion journals only changed retained directory/index pages in place, so it can shrink a directory with zero
free blocks. Freed blocks remain quarantined until commit; a later write in the same
batch cannot overwrite data needed by rollback. The journal has 130 record slots;
recovery still accepts the previous 67-record JNL1 format.

This follows the block-number absorption and commit/install ordering in
[xv6 `kernel/log.c`](https://github.com/mit-pdos/xv6-riscv/blob/riscv/kernel/log.c).
`write_inode` and bitmap mutation sites mark metadata pages; `log_write` keeps the
last changed directory page per block number. Owned page copies in `pending` retain
uncommitted bytes even when the LRU is smaller than the transaction, and cannot be
flushed to their home positions before the commit header. The single filesystem
mutex already excludes concurrent transactions, so xv6's concurrent `begin_op`/
`end_op` grouping is not required here.

Normal allocations keep 16 free blocks. Same-size or smaller explicit metadata
replacements can use that reserve. Submission additionally budgets every active job's
remaining source/tile/final/inode needs and two conservative metadata copies, returning
507 before creating a directory when capacity is insufficient. Allocation rollback
restores the snapshot and removes cached blocks that are free in the restored bitmap.
An I/O failure during commit poisons the mount and requires remounting.
All operational entry points then reject requests before reading mutable state or
performing further writes, and destruction closes the image without flushing it.
Only diagnostic statistics remain available, with `needs_remount=true`. The server
exposes that flag in `/api/state`; a fresh mount resolves the journal before use.

Each successful commit has five persistence barriers: new COW data, journal records,
commit header, home pages, cleared header. Dispatch changes memory only. Up to four validated tile results from the same job and one completion checkpoint
commit in one transaction; the final BMP and COMPLETED
checkpoint also commit together. A durable startup epoch occupies the high 16 bits of
attempt IDs, preventing reuse after a crash before the first checkpoint. Graceful
shutdown checkpoints active jobs once.

## Time domains and reboot recovery

OSJOB3 persists each observed timestamp as UTC Unix milliseconds, monotonic
milliseconds and `/proc/sys/kernel/random/boot_id`. UTC stamps support display;
`duration_ms` is calculated from monotonic values only when both endpoints belong
to the same kernel boot. Cross-boot totals return `null` with `cross_boot` status.
Wall-clock reversal within a boot retains the correct monotonic duration and is
marked `wall_clock_adjusted`; clock corrections never change watchdog or scheduler
deadlines, authentication expiry or connection limits.

Recovery labels checkpointed RUNNING attempts `SERVER_RESTART`, `HOST_REBOOT` or
`LEGACY_RESTART`, and leaves their unobserved ends empty. Recovery time is not an
execution end. Already completed jobs retain their original completion timestamp;
valid completed metadata is not rewritten merely because the server restarts.
OSJOB2 remains readable, with its raw values preserved as legacy monotonic fields.
Without a recorded boot identity its UTC date and elapsed duration remain unknown.
The browser displays those uncertainties explicitly and uses UTC endpoints for
its timeline, never subtracting unrelated monotonic clocks.

## Failure ownership and cleanup

SIGCHLD enters the event loop through signalfd. The server calls waitpid with WNOHANG
until no exited child remains. It records failure, removes that attempt from the
active set, requeues when necessary and starts a replacement PID. SIGSTOP may generate
SIGCHLD but does not count as an exit in this wait path, so the watchdog handles it.

Workers use PR_SET_PDEATHSIG and verify their parent, so a crashed server does not leave
live workers indefinitely. Shared memory uses anonymous memfd objects. Their descriptors
and mappings disappear after both server and worker release them. Tests explicitly own
and reap orphaned test workers through a subreaper before cleaning their temporary disk.

## Code lookup

| Mechanism | Source and entry point |
|---|---|
| Ready queue selection | `src/scheduler.cpp`, `Scheduler::pop` |
| Process creation and inheritance | `src/server/server.cpp`, `Server::spawn` |
| Failure detection and requeue | `Server::reap`, `Server::tick` |
| First durable result wins | `Server::result` |
| Job restart scan | `Server::recover` |
| HTTP framing and limits | `Server::client_io` |
| File allocation and rollback | `src/fs/fs.cpp`, `Impl::content`, `Impl::transaction` |
| Journal commit and recovery | `Impl::commit`, `Impl::replay` |
| Bitmap/reference consistency | `Impl::check` |
| Halo and pixel math | `src/image/image.cpp`, `halo`, `process` |
| Worker frame validation | `src/worker/worker.cpp`, `worker_main` |

## Deliberate departures from the initial plan

- 2,048 inodes match the planned 64 inode-table blocks at 128 bytes per inode.
- A 132-block metadata journal gives an explicit crash-consistency mechanism.
- memfd supplies anonymous shared mappings instead of named shm_open objects.
- One filesystem mutex matches the single server event loop. There is no claim of
  parallel filesystem readers or shared cache ownership between processes.
- Lossless BMP output and browser-to-PPM conversion avoid external image codec libraries.
- Default disk size remains 64 MiB; the launcher and 4K experiments select 128 MiB.
- Shared memory removes socket pixel payloads. It does not remove all user-space copies.


## Bounded group commit and terminal-job deletion

Validated results remain volatile and their workers remain busy until `flush_results`
persists the batch. The loop checks a 2 ms merge window; it is not a hard real-time
latency guarantee under other work. Results are grouped per job for failure isolation.
`--group-tiles 1` commits immediately per result. Failed batches restore job memory;
restart recomputes uncommitted work. CRC32 uses a table with the unchanged polynomial,
initial value and final inversion; the disk/protocol checksum format is unchanged.

`remove_tree` journals one parent-directory shrink and the subtree's inode/bitmap
release in a single transaction, without allocation. The API permits owners/admins to
delete terminal jobs only after their workers stop. Old backups remain snapshots.
Readiness returns 503 on a poisoned mount; diagnostic state remains readable and the
UI disables operations until the server is restarted and the journal is replayed.

New-image formatting persists a CRC-protected intent plus its parent directory entry
before sizing the file. A recognized incomplete format can be retried; once normal
superblock installation starts, the existing redo journal completes recovery. This
does not silently reformat arbitrary damaged images and does not promise recovery
from arbitrary byte tears or hardware that violates persistence barriers.

PNG/JPEG decoding is isolated in `src/image/codecs.cpp`, using the pinned MIT-licensed
stb header. Dimensions are checked before pixel allocation and decoded sources count
toward the memory budget. Output remains lossless BMP; EXIF orientation/color-profile
processing is outside this implementation.
