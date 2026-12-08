#!/usr/bin/env python3
"""Exercise the actual worker with short reads, invalid frames and truncated input."""
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
import zlib

HEADER = struct.Struct("<IIIIQIIIIIIIIII")
MAGIC = 0x4f534950
BIN = Path(sys.argv[1]).resolve()

def frame(data, **changes):
    fields = dict(magic=MAGIC, version=1, kind=1, operation=1, job=1, tile=0,
                  attempt=1, width=7, height=5, radius=0, delay=0,
                  length=len(data), checksum=zlib.crc32(data), shared=0, reserved=0)
    fields.update(changes)
    return HEADER.pack(*fields.values())

def exchange(packet, expected_status, expected_pixels=None):
    parent, child = socket.socketpair()
    parent.settimeout(5)
    proc = subprocess.Popen([str(BIN), "--worker", str(child.fileno()), "-1"], pass_fds=(child.fileno(),), stderr=subprocess.PIPE)
    child.close()
    try:
        # Every write deliberately ends before a header/pixel boundary.
        for start in range(0, len(packet), 7):
            try: parent.sendall(packet[start:start + 7])
            except BrokenPipeError: break
            time.sleep(.001)
        parent.shutdown(socket.SHUT_WR)
        received = bytearray()
        while True:
            chunk = parent.recv(11)
            if not chunk: break
            received.extend(chunk)
        stderr = proc.communicate(timeout=5)[1].decode(errors="replace")
        assert proc.returncode == expected_status, (proc.returncode, stderr)
        assert not any(s in stderr for s in ("AddressSanitizer", "LeakSanitizer", "runtime error:")), stderr
        if expected_pixels is None:
            assert not received, "invalid input produced a result"
        else:
            values = HEADER.unpack_from(received)
            assert values[0] == MAGIC and values[2] == 2 and values[11] == len(expected_pixels)
            assert values[12] == zlib.crc32(expected_pixels)
            assert received[HEADER.size:] == expected_pixels
    finally:
        parent.close()
        if proc.poll() is None: proc.kill()
        proc.wait()

data = bytes(range(105))
exchange(frame(data) + data, 0, bytes(255-v for v in data))
exchange(frame(data, checksum=0) + data, 3)
exchange(frame(data, length=0xffffffff), 3)
exchange(frame(data, width=0), 3)
exchange(frame(data, operation=9) + data, 3)
exchange(frame(data, shared=1), 3)
exchange(frame(data) + data[:13], 0)
print("PASS worker IPC: 7-byte input fragments, 11-byte result reads, CRC, length, dimension, opcode, SHM-mode rejection and truncated input")
