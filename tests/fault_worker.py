#!/usr/bin/python3
"""Deliberately invalid worker replies for server-side acceptance tests only."""
import os
import signal
import socket
import struct
import sys
import time
import zlib
from run import reference

signal.pthread_sigmask(signal.SIG_SETMASK, [])
signal.signal(signal.SIGPIPE,signal.SIG_IGN)
HEADER=struct.Struct('<IIIIQIIIIIIIIII')
sock=socket.socket(fileno=int(sys.argv[2]));mode=os.environ['OSLAB_TEST_WORKER_MODE']
saved=None
def read(n):
    out=bytearray()
    while len(out)<n:
        part=sock.recv(n-len(out))
        if not part:raise EOFError
        out.extend(part)
    return bytes(out)
try:
    while True:
        fields=list(HEADER.unpack(read(64)));data=read(fields[11])
        if saved is not None:
            sock.sendall(saved)
            while True:time.sleep(1)
        w,h,r=fields[7],fields[8],fields[9]
        image=reference(w+2*r,h+2*r,data,('gray','invert','blur')[fields[3]])
        result=b''.join(image[((y+r)*(w+2*r)+r)*3:((y+r)*(w+2*r)+r+w)*3] for y in range(h))
        fields[2]=2;fields[9]=0;fields[11]=len(result);fields[12]=zlib.crc32(result)
        target=fields[5]==0 and (fields[6]&65535)==1
        if target and mode=='bad_crc':fields[12]^=1
        if target and mode=='wrong_attempt':fields[6]+=123
        if target and mode=='length':fields[11]=1000000
        packet=HEADER.pack(*fields)+result
        if target and mode=='partial':sock.sendall(packet[:64+len(result)//2]);break
        if target and mode=='duplicate':packet+=packet
        sock.sendall(packet)
        if target and mode=='late':saved=packet
except (EOFError,BrokenPipeError,ConnectionResetError):pass
finally:sock.close()
