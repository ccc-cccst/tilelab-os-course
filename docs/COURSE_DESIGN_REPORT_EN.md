# Course Design Report

> **Template Mapping Note**: This English report follows the structure of `Report_Template.doc` (*Introduction*, *Implementation Details*, *Execution Instruction*, *Result Presentation*) and incorporates every mandatory item in Section 6.3 of *OS_Course_Project_Guide_EN.pdf* (system architecture, key data structures, scheduling and fault recovery procedures, disk layout, test results, known limitations, and team member contributions). Before printing for submission to B1c-501 (before December 25, 2026; unstapled), paste this content into `Report_Template.doc`, delete all green template hint text, and fill in the bracketed `[...]` team metadata.

---

## Cover Metadata

- **Title**: TileLab: Parallel Image Processing and Fault Recovery System
- **Group ID**: `[Enter Group ID, e.g., XX]`
- **Name**: `[Member 1 (ID), Member 2 (ID), Member 3 (ID), Member 4 (ID)]`
- **Course**: Operating System Course Training
- **Course ID**: `084100851`
- **Teacher**: Yanwu Xu (Frank)
- **Date**: `2026-12-08`

---

## 1. Introduction

### 1.1 Background and Objectives
Modern data-intensive workloads split large inputs into independent partitions for parallel multi-process execution while preserving data consistency across worker crashes, process hangs, and server restarts. In this course design, we built **TileLab**, an interactive parallel image processing and fault recovery system running on Linux (Ubuntu / WSL2, kernel `6.6.87.2-microsoft-standard-WSL2`). The server, scheduler, worker pool, and custom inode-based file system are implemented in dependency-free **C++17** (`-std=c++17 -Wall -Wextra -Wpedantic -Werror`), paired with a native HTML5/Canvas browser interface.

### 1.2 Implemented Functions
1. **Multi-Client Architecture & Role-Based Access Control**: A nonblocking HTTP/1.1 server supporting concurrent client connections, `getrandom` session-token authentication, and role separation between regular users (`alice`, `bob`, isolated to their own jobs) and the administrator (`admin`, global cluster/queue/disk observability and fault/backup control).
2. **Parallel Image Processing with Neighborhood Consistency**: Partitioning RGB8 images into $128 \times 128$ tiles for **Grayscale**, **Color Inversion**, and **$5 \times 5$ Gaussian Blur** (kernel $[1,4,6,4,1]$, normalized by $256$) with a 2-pixel clamp-to-edge **halo** so tiled blur matches whole-image serial processing with zero pixel error.
3. **Real Worker Pool, Dual IPC & Non-Preemptive Priority Scheduling**: A pre-forked pool of real Linux `fork+exec` worker processes (`--workers 4` by default) communicating over `AF_UNIX` `socketpair` frames or anonymous `memfd_create` + `mmap` shared memory (`--ipc socket|shm`), scheduled by a tile-granularity non-preemptive priority scheduler (`high` before `normal`, FIFO within priority).
4. **Custom Inode File System with Crash & Full-Disk Consistency**: A fixed-capacity simulated disk (`64 MiB` default, `128 MiB` recommended for 4K workloads) using `4 KiB` blocks, superblock, block/inode bitmaps, `2,048` 128-byte inodes (10 direct + single + double indirect pointers), nested directories, copy-on-write (COW) replacement, **16 reserved metadata blocks** (preventing `ENOSPC` deadlocks on `remove()`), and a **132-block checksummed incremental metadata redo journal (`JNL2`)**.
5. **Fault Detection, Recovery, Cross-Boot Timing & Speculative Execution**: `signalfd`-driven `SIGCHLD` reaping (`waitpid(..., WNOHANG)`), original-priority tile requeueing, automatic worker replacement, CRC32/length/attempt-ID validation (*first durable commit wins*), cross-boot clock-domain tracking (`OSJOB3` with `TimePoint`: `unix_ms`, `monotonic_ms`, `kernel_boot_id`), plus a watchdog timer and optional **speculative execution** (`--speculative`) for `SIGSTOP`-stalled workers.
6. **Observability & All Four Optional Extensions**: Real-time web visualization (processing canvas, ready queues & PID Gantt timeline, per-tile attempt history, live Disk X-Ray with per-file physical block highlighting & `fsck`), plus **configurable LRU block cache**, **consistent physical disk backup/restore**, **server-crash job resumption**, and **controlled scheduling policy comparison** (`priority`, `fcfs`, `aging`, `fair`).

---

## 2. Implementation Details

### 2.1 System Architecture
TileLab adopts a **single-storage-owner, stateless-worker** architecture inspired by the single-threaded Reactor pattern (`poll()` event loop) and MIT `xv6`-style redo logging:

```text
+-------------------------------------------------------------------------+
| Browser / CLI Clients (alice, bob, admin)                               |
+------------------------------------+------------------------------------+
                                     | HTTP/1.1 (nonblocking poll)
                                     v
+-------------------------------------------------------------------------+
| Server Process (src/server/server.cpp)                                  |
|  - Auth & Session Store (24B getrandom tokens, owner/admin checks)      |
|  - Job/Tile/Attempt State Machine (OSJOB3) & Scheduler                  |
|  - Fault Manager (signalfd SIGCHLD + waitpid + watchdog + speculation)  |
|  - Custom Inode File System (src/fs/fs.cpp) + Private LRU Block Cache   |
|    * Exclusive flock() on disk.img; poisoned-mount isolation on EIO     |
+------------------+-----------------------------------+------------------+
                   | 64B Framed Control +              | memfd mmap (shm)
                   | Socket Payload (socket)           | or socketpair
                   v                                   v
+-------------------------------------------------------------------------+
| Independent Worker Pool (fork + execv "--worker", >= 4 Linux PIDs)      |
|  - PR_SET_PDEATHSIG(SIGKILL), SYS_close_range, stateless pixel compute  |
+-------------------------------------------------------------------------+
```

**Key Design Trade-offs**:
- *Single Disk Owner vs. Multi-Process Disk Access*: Only the server process opens `disk.img` under an exclusive `flock`. Workers never touch storage metadata or caches, guaranteeing that an unexpected `SIGKILL` during computation cannot corrupt bitmaps, inodes, or the LRU cache.
- *Single Event Loop vs. Per-Client Threads*: Multiplexing client sockets, worker sockets, and `signalfd` in one `poll()` loop eliminates lock contention on job queues and tile state transitions, while a `std::recursive_mutex` protects `FileSystem` APIs when invoked concurrently in unit checks.
- *Dual-Domain Timestamps (`TimePoint`)*: Because `CLOCK_MONOTONIC` resets across host/VM reboots, persistent `OSJOB3` records store `unix_ms`, `monotonic_ms`, and `kernel_boot_id`. Elapsed durations are computed only when both endpoints share the same `boot_id` and valid monotonic order (preventing negative durations across reboots).

---

### 2.2 Key Data Structures

#### (a) On-Disk Inode and Directory Entry (`include/fs.h`, `src/fs/fs.cpp`)
- **`DiskInode` (`128 B`, `static_assert` verified)**:
  - `type` (`uint32_t`: `1` regular file, `2` directory), `links` (`uint32_t`), `size` (`uint64_t`), `created` / `modified` (`uint64_t`), `direct[10]` (`uint32_t`), `single` (`uint32_t` single-indirect block, `1,024` pointers), `doubly` (`uint32_t` double-indirect block, up to `1,024 × 1,024` blocks), and `reserved[48]`.
- **Directory `Entry` (`64 B`, `static_assert` verified)**:
  - `inode` (`uint32_t`), `type` (`uint32_t`), `name[56]` (null-terminated component, max 55 chars, max path depth 16).

#### (b) IPC Frame Header (`include/protocol.h`)
- **`Frame` (`64 B`, `static_assert` verified)**:
  - `magic` (`0x4f534950`), `version` (`1`), `type` (`TASK=1`, `RESULT=2`), `operation` (`GRAY=0`, `INVERT=1`, `BLUR=2`), `job` (`uint64_t`), `tile`, `attempt`, `width`, `height`, `radius`, `delay_ms`, `length`, `checksum` (CRC32), `shared` (`0` socket / `1` memfd), `reserved`.

#### (c) Job, Tile, Attempt, and TimePoint (`include/common.h`, `include/scheduler.h`)
- **`TimePoint`**: `{ uint64_t unix_ms; uint64_t monotonic_ms; std::string boot_id; }`.
- **`Job`**: Stores immutable `id`, `owner`, `operation`, `high` priority flag, dimensions, `submitted`/`completed` (`TimePoint`), `status` (`RUNNING`/`COMPLETED`/`FAILED`), `done` counter, and `std::vector<Tile> tiles`.
- **`Tile`**: Tracks bounding `Rect`, `state` (`WAITING`/`RUNNING`/`COMPLETED`), `retries`, `next_attempt`, `std::set<uint32_t> active` (supporting concurrent speculative attempts), and `std::vector<Attempt> attempts` (each recording `id`, `pid`, `start`, `end`, `outcome`).

---

### 2.3 On-Disk Layout & Custom File System Design

For a default `64 MiB` image (`16,384 × 4,096 B` blocks; `128 MiB` = `32,768` blocks):

```text
Block:  [  0  |   1   |   2   |  3 .. 66  |  67 .. 198  | 199 .. total-1 ]
Region: |Super| Block | Inode |Inode Table| Redo Journal|   Data &       |
        |block| Bitmap| Bitmap| (2048×128B|  (1 header +| Indirect Blocks|
        |     |       |       | =64 blks) | 131 data)   | (16 reserved)  |
```

- **Directory Hierarchy on Custom FS**:
  - `/users.dat` (preconfigured demo credentials: `alice`, `bob`, `admin`)
  - `/nextid` (persisted 8-byte monotonic job counter)
  - `/jobs/job_<id>/source.ppm` (uploaded source image in RGB8 PPM)
  - `/jobs/job_<id>/job.meta` (`OSJOB3` metadata with clock-domain records, backward-compatible with `OSJOB2`)
  - `/jobs/job_<id>/tiles/tile_<k>.bin` (`TileFile` header with CRC32 + tile RGB8 pixels)
  - `/jobs/job_<id>/final.bmp` (assembled lossless 24-bit BMP result)
- **Crash-Consistent Update Protocol (`Impl::transaction` & `Impl::commit`)**:
  1. Snapshot in-memory `sb`, `blocks`, `ibits`, `nodes` and track modified metadata page indices.
  2. Allocate unused blocks (COW) outside the 16-block `remove()`/`overwrite` reserve, write/flush new data via `putblock()` + `flush()` + `fdatasync()` *before* updating metadata. On mid-allocation `ENOSPC`, the catch block restores the snapshot and evicts/invalidates any dirty cache entries belonging to freed blocks.
  3. Write only dirty metadata pages (`JNL2` incremental journal, backward-compatible with `JNL1`) with payload CRC32 to the journal region, `fdatasync()`, write the `Journal` commit header (`block 67`), and `fdatasync()`.
  4. Apply dirty metadata pages to blocks `0..66`, `fdatasync()`, and clear block `67`. Any I/O failure during commit sets `poisoned = true` so subsequent API calls reject access until remount. On mount, `replay()` verifies the journal CRC32 and replays committed metadata before `check()` (`fsck`) validates block/inode/link consistency.
- **Configurable LRU Block Cache**: Hash map (`block_id -> Cached`) + doubly linked list (`std::list<uint32_t>`) tracking `hits`, `misses`, `reads`, `writes`, and `dirty` bits, flushed on `sync()`, `commit()`, `backup()`, and unmount.

---

### 2.4 Scheduling and Fault Recovery Procedures

#### Scheduling Procedure (`Scheduler::pop` & `Server::dispatch`)
- **Non-Preemptive Priority (Default)**: Whenever a worker slot is idle (`!busy && !dying && pid > 0`), `Scheduler::pop()` selects the earliest queued `high`-priority tile; if none exists, it pops the head of `normal` tiles (FIFO within each level). Running tiles are never preempted when high-priority jobs arrive.
- **Alternative Policies**:
  - `fcfs`: Strict global arrival order (`sequence`).
  - `aging`: Promotes any `normal` tile whose wait time `now - queued >= aging_ms` ahead of queued `high` tiles.
  - `fair`: Tracks `high_streak`; after 3 consecutive `high` dispatches, serves 1 `normal` tile if waiting (3:1 weighted fairness).

#### Fault Detection and Recovery Procedure (`Server::reap`, `Server::tick`, `Server::result`)
1. **Detection & Reaping**: External terminal `kill -9 <PID>` or admin `/api/kill?pid=<PID>` triggers `SIGCHLD`, delivered synchronously into `poll()` via `signalfd`. `Server::reap()` loops `waitpid(-1, &status, WNOHANG)` to reap all exited children with zero zombies.
2. **Attempt Recording & Requeueing**: If the exited worker was `busy`, `reap()` erases its `attempt` from `t.active`, records `SIGNAL_9` / `ADMIN_KILL` / `EXIT_<code>` and `TimePoint`, increments `t.retries`, and if `t.state != COMPLETED` and `t.active.empty()`, resets `t.state = WAITING` and pushes the tile back to `scheduler` at `j.high` (original priority). `spawn(i)` immediately forks a replacement worker.
3. **Watchdog & Speculative Execution (`tick`)**: If a busy worker hangs (`kill -STOP` or deadlock) past `timeout_ms` (default `5000 ms`), `tick()` terminates it with `TIMEOUT`. When `--speculative` is enabled and the ready queue is empty, an idle worker receives a second `SPECULATIVE_DISPATCH` attempt for any tile running longer than `timeout_ms / 2`.
4. **Idempotent Commit (`result`)**: Incoming frames are checked for `magic`, `version`, `job`, `tile`, `attempt`, dimensions, byte length, and payload CRC32. Only if `t.state != COMPLETED && t.active.count(f.attempt)` is the tile durably written via `fs.put()`, incrementing `j.done` **exactly once**. Any competing speculative workers on that tile are terminated as `SUPERSEDED`.

---

## 3. Execution Instruction

All compilation and tests are executed in Linux (Ubuntu / WSL2) inside `code/`.

### 3.1 Build and Verification Commands
```bash
# 1. Build core binary (C++17, strict -Wall -Wextra -Wpedantic -Werror)
make all

# 2. Verify Stage 0 ABI / struct layout contracts
make contracts

# 3. Run unit tests + Stage 1-3 integration gates
make test

# 4. Run chaos resilience test (both socket & shm: 8 jobs, 10 kills, 1 server crash)
make chaos-test

# 5. Build and run full suite + chaos test under ASan & UBSan
make sanitizer-test

# 6. Run controlled scheduling, cache, and 4K IPC benchmarks
make benchmarks

# 7. Verify current production fingerprints and recorded acceptance evidence
python3 -B tests/acceptance_receipt.py
```

### 3.2 Starting the Server and CLI Utilities
- **Linux**:
  ```bash
  ./build/oslab --disk state/disk.img --disk-mb 128 --workers 4 \
    --port 8080 --cache 64 --delay 300 --ipc socket --speculative
  ```
- **Windows (via WSL2 helper)**:
  ```powershell
  .\start.ps1 -Port 8080 -Delay 300 -Ipc socket
  ```
- **Standalone Verification & Offline `fsck`**:
  ```bash
  ./build/oslab serial blur input.ppm reference.bmp
  ./build/oslab verify blur input.ppm downloaded.bmp   # Expects: Max Pixel Diff = 0
  ./build/oslab fsck state/disk.img                   # Run only when server is stopped
  ```
- **Demo Accounts**: `alice` / `alice123` (regular user), `bob` / `bob123` (regular user), `admin` / `admin123` (administrator).

---

## 4. Result Presentation

### 4.1 Functional, Crash-Consistency & Long-Run Verification
- **Live Visualization**: Verified in browser automation (`output/playwright/stage1-running.png`, `output/playwright/stage1-admin.png`, and `output/playwright/boot-time-fix-20261208/`). The UI renders processed tile bitmaps, switches completed jobs to direct whole-image loading while canceling in-flight tile fetches, highlights all `6,083` physical blocks of selected files (`final.bmp`) in Disk X-Ray, and runs `fsck` (`{"ok":true,"missing":0,"duplicate":0,"orphan":0,"bad_links":0}`).
- **Chaos Resilience (`make chaos-test` & `make sanitizer-test`)**: Across both `socket` and `shm` transports (`evidence/stageall-chaos-20261208-145318-545/checks.log`; 8 concurrent jobs, 10 confirmed worker `SIGKILL`s, and 1 mid-run server crash/restart per transport), all **16/16** output images achieved **`Max Pixel Diff = 0`** and exact **SHA-256 match** against an independent Python reference, with `fsck` passing, zero zombies, and zero ASan/UBSan errors.
- **QEMU/KVM Power-Loss & Cross-Kernel Reboot Verification** (`docs/TIMING_FIX_ACCEPTANCE_2026-12-08.md`):
  - **96 power-loss windows** (48 natural writeback + 48 forced writeback, including `free=0` deletion and cache on/off) passed `fsck` and old/new state invariants (`0` failures).
  - **Cross-kernel (`Linux 6.18.67 -> 6.12.121`) & same-kernel reboots** passed data recovery and cross-boot timing contracts (`0` negative durations across `110,428` job and `994,431` attempt timing observations).
  - **Storage boundary matrix**: `942` commit cut points, `510` replay-reinterrupt cut points, `8` corrupt journal classes rejected without disk writes, and `27` EIO isolation points passed.
- **Accumulated 1-Hour Soak Runs (Both Transports)**: Under `socket` (`3,600.33 s` monotonic) and `shm` (`3,600.76 s` monotonic) with 4 concurrent clients, **`24,552` verified jobs** (`12,272` socket + `12,280` shm), **`118` confirmed worker fault recoveries**, and **`766` idle backup/restores** passed with stable boundary file descriptors (`10→10` and `14→14`) and zero server restarts.

### 4.2 Quantitative Extension Results

#### (a) LRU Block Cache Hit Rate vs. Capacity
Measured on a fixed hot/warm/cold access sequence (`16,384` total accesses across `48` files + root directory; `evidence/stage2-benchmarks-locality-aging-20261208-134406-10596/cache.csv`):

| Cache Capacity (`4 KiB` blocks) | Hits | Misses | Hit Rate |
| :---: | :---: | :---: | :---: |
| `0` (Disabled) | 0 | 16,384 | 0.00% |
| `4` | 10,844 | 5,540 | 66.19% |
| `8` | 13,118 | 3,266 | 80.07% |
| `16` | 14,983 | 1,401 | 91.45% |
| `32` | 16,143 | 241 | 98.53% |
| `64` / `128` | 16,335 | 49 | 99.70% |

*(Embed figure: `code/evidence/boot-time-fix-20261208/figures/cache-capacity.png`)*

#### (b) Scheduling Policy Comparison
Measured with 4 workers, `0 ms` demo delay, `aging_ms = 120 ms`, 3 repetitions per policy on staggered high/normal jobs (`evidence/stage2-benchmarks-locality-aging-20261208-134406-10596/scheduling-summary.json`):

| Policy | High-Priority Wait (Mean ± SD) | Normal Turnaround (Mean ± SD) | Slowest Normal Job (Max) | Actual Aging Bypasses |
| :--- | :---: | :---: | :---: | :---: |
| `priority` | `90.86 ± 50.13 ms` | `482.17 ± 5.91 ms` | `490 ms` | `0` |
| `fcfs` | `342.69 ± 48.00 ms` | `268.50 ± 4.23 ms` | `274 ms` | `0` |
| `aging` (`120 ms`) | `209.92 ± 168.14 ms` | `357.83 ± 4.45 ms` | `364 ms` | `432` |
| `fair` (`3:1`) | `126.31 ± 73.46 ms` | `483.17 ± 7.73 ms` | `491 ms` | `0` |

*(Embed figure: `code/evidence/boot-time-fix-20261208/figures/scheduling-policies.png`)*

#### (c) 4K Blur IPC Scaling (`socket` vs. `shm`)
Measured on a `3840 × 2160` (`510` tiles) Gaussian blur workload (`evidence/stage3-ipc-metrics-20261208-142617-23326/ipc.csv`):

| Workers | Socket Mean Time | SHM (`memfd`) Mean Time | Speedup (Socket / SHM) |
| :---: | :---: | :---: | :---: |
| `1` | `1,093.7 ms` | `1,063.7 ms` | `1.00× / 1.00×` |
| `2` | `578.3 ms` | `556.0 ms` | `1.89× / 1.91×` |
| `4` | `443.7 ms` | `388.3 ms` | `2.46× / 2.74×` |
| `8` | `401.0 ms` | `387.0 ms` | `2.73× / 2.75×` |

- `socket` transferred `51,351,840` pixel bytes over sockets (`4,107` `strace` `read/write` calls under 4 workers), whereas `shm` transferred `0` pixel bytes over sockets (`2,065` `strace` `read/write` calls). Full end-to-end 4K grayscale HTTP+FS runs converged to `~1.05–1.10 s` after `JNL2` incremental logging (each run executing `514` transactions, `2,544` log records, and `2,570` barriers).

*(Embed figure: `code/evidence/boot-time-fix-20261208/figures/ipc-scaling.png`)*

---

## 5. Known Limitations

1. **Single-Host Ownership**: Designed for one server process on localhost (`INADDR_LOOPBACK`) managing one `disk.img`; multi-node distribution is out of scope.
2. **Physical Power-Loss Scope**: VM power-loss tests assume 512 B sector atomicity; real physical power pulls, host Windows/NTFS power loss, intra-sector byte tearing, and crashes during initial formatting were not tested.
3. **Full-Path SHM vs. Socket Parity**: While `shm` removes socket pixel copies and scales better in pure transport+compute microbenchmarks (`388.3 ms` vs. `443.7 ms` at 4 workers), full HTTP+FS 4K runs (`~1.05–1.1 s`) remain bounded by per-tile `fdatasync()` barriers and user-space `memcpy`.
4. **Codec Scope**: Native C++ decoding supports RGB8 PPM (`P6`) and uncompressed 24-bit BMP (up to `8192 × 8192`, `24M` pixels); other formats rely on browser canvas conversion.

---

## 6. Team Member Contributions

> **Action Required**: Replace the placeholders below with actual team member names, student IDs, and verified responsibilities before submission.

| Team Member | Student ID | Primary Responsibilities | Contribution Share |
| :--- | :--- | :--- | :---: |
| `[Member 1 (Tech Lead)]` | `[ID]` | `[e.g., Architecture, Scheduler, Worker Pool, Fault Recovery & Watchdog]` | `[e.g., 25%]` |
| `[Member 2]` | `[ID]` | `[e.g., Custom Inode FS, JNL2 Redo Journal, LRU Cache, Backup/Restore, fsck]` | `[e.g., 25%]` |
| `[Member 3]` | `[ID]` | `[e.g., Nonblocking HTTP Server, Auth, Image Codecs & Halo Blur, IPC SHM]` | `[e.g., 25%]` |
| `[Member 4]` | `[ID]` | `[e.g., Web Visualization UI, Disk X-Ray, Automated Tests & Benchmark Plots]` | `[e.g., 25%]` |

---

## References

1. Andrew S. Tanenbaum and Herbert Bos, *Modern Operating Systems*, 4th Edition, Pearson, 2014.
2. Russ Cox, Frans Kaashoek, and Robert Morris, *xv6: A Simple, Unix-like Teaching Operating System*, MIT PDOS (`mit-pdos/xv6-riscv`).
3. Jeffrey Dean and Sanjay Ghemawat, *MapReduce: Simplified Data Processing on Large Clusters*, OSDI, 2004.
4. `sysprog21`, *simplefs: A Simple File System for Linux Kernel*, GitHub (`sysprog21/simplefs`).
5. Linux Programmer's Manual, *`clock_gettime(2)`*, *`signalfd(2)`*, *`memfd_create(2)`*.
