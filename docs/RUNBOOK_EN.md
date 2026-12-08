# TileLab runbook

## Build and run

Run `make all` in Linux with g++ supporting C++17. Start:

```bash
./build/oslab --disk state/disk.img --disk-mb 128 --workers 4 \
  --port 8080 --cache 64 --delay 300 --ipc socket --speculative
```

Visit `http://localhost:8080`. Login credentials are alice/alice123,
bob/bob123 and admin/admin123. Each browser tab stores its own session token.
Use Ctrl+C for a graceful shutdown. Restart with the same image to load saved jobs.
New disks default to 64 MiB unless overridden. Use 128 MiB for the measured 4K cases.

## Demonstration sequence

1. Alice submits the generated sample with normal priority and grayscale.
2. Bob submits a high-priority blur while Alice still has queued tiles.
3. Admin inspects ready queues and PID lanes. Running normal tiles finish, and the
   next idle worker receives a queued high-priority tile.
4. Admin terminates a busy worker. Also exercise external `kill -9 PID`.
   The server reaps it, records the failed attempt and requeues its uncommitted tile.
5. Inspect that tile's attempts and download its completed image.
6. Run fsck and inspect block ownership. Expand a file's direct/indirect metadata.
7. If demonstrating hangs, send `kill -STOP PID` to a busy worker. Speculation can
   start after half the watchdog timeout when the normal queue is empty. The watchdog
   otherwise kills an attempt after its full timeout. First durable result wins.

The delay slider is for projected demonstrations. Set it to zero for measurements.
Do not claim millisecond recovery independently of the configured timeout.

## Verification commands

`make test` runs filesystem, image, scheduler and IPC checks plus integration gates.
`make sanitizer-test` builds separate ASan/UBSan binaries and includes chaos tests.
`make chaos-test` executes eight jobs on each IPC engine, kills ten busy workers and
crashes/restarts the server. Test seed: 20261207. Output verification uses an independent
Python implementation and compares every output byte and its SHA-256 digest.

For a downloaded result:

```bash
./build/oslab serial blur original.ppm reference.bmp
./build/oslab verify blur original.ppm downloaded.bmp
```

Success prints `Max Pixel Diff = 0`. Stop the server before standalone
`./build/oslab fsck state/disk.img`; the administrator endpoint works while it runs.

## Backup, recovery and failure semantics

The backup endpoint flushes the cache and takes a consistent physical copy under the
filesystem mutex. Restore validates the header and payload CRC, mounts and checks a
staged copy, then replaces the image. Active jobs must finish before restore.
The restored job set intentionally reflects the backup's point in time.

Worker failure preserves committed tiles. Server restart validates checksummed tile
files and dispatches only missing tiles. A file update first writes new data blocks,
then commits a checksummed metadata redo record before changing home metadata.
The mount path replays a committed journal and runs consistency checks.

## Evidence and cleanup

Each run registers its hostname, kernel, command line, source/binary fingerprints,
seed and unique temporary paths. Evidence under `evidence/` includes real state,
attempt histories, inputs, downloaded images, independent references and verification
JSON. Successful tests reap all owned processes and delete only their registered
temporary images. Cleanup receipts distinguish tmpfs memory from disk allocation.
Failed runs retain diagnostic copies until the issue is fixed and verified.

## Troubleshooting and limits

- Port busy: choose `--port 8081` and update the URL.
- Image busy: an exclusive flock prevents two server instances from sharing a disk.
- Full custom disk: use a different new 128 MiB image or remove unneeded files through
  a controlled filesystem workflow. A failed write must preserve prior valid data.
- Only PPM/P6 and uncompressed 24-bit BMP decode in C++. Browser upload handles other
  formats through canvas conversion. Output uses lossless BMP.
- The cache benchmark measures the application's block cache, not host page-cache hits.
- Shared memory still performs user-space copies. Measured full-path performance is
  similar for both transports because metadata submission also consumes time.
- OSJOB3 timestamps carry UTC Unix milliseconds, monotonic milliseconds and a kernel
  boot UUID. Durations use monotonic values only within one boot. Cross-boot totals
  and unobserved crash ends display as unknown; OSJOB2 remains readable without
  guessing its missing UTC dates. Watchdogs and scheduling use monotonic time.
- The unified acceptance record lists the exact versions tested under QEMU/KVM
  power loss and cross-kernel restart. Physical hardware power loss remains untested.
- No report or presentation claims should invent team contributions or absent results.
