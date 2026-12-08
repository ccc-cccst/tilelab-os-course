"""Experiment-owned NBD device with explicit volatile 512-byte write cache.

FLUSH/FUA is the only ordinary path to stable backing. A cut may discard all
pending sectors, or persist an adversarial deterministic subset, then drop RAM.
Protocol: https://github.com/NetworkBlockDevice/nbd/blob/master/doc/proto.md
"""
import hashlib,json,os,socket,struct,threading,time
from pathlib import Path
MAGIC=0x4e42444d41474943;OPTIONS=0x49484156454f5054;REPLY=0x3e889045565a9
def exact(sock,n):
    data=bytearray()
    while len(data)<n:
        part=sock.recv(n-len(data))
        if not part:raise EOFError
        data.extend(part)
    return bytes(data)
class Device:
    def __init__(self,backing,path,trace):
        self.backing=Path(backing);self.path=Path(path);self.trace=Path(trace);self.fd=os.open(self.backing,os.O_RDWR);self.size=self.backing.stat().st_size
        self.pending={};self.lock=threading.RLock();self.seq=0;self.counts={};self.stop=False;self.error=None;self.conn=None
        self.listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.listener.bind(str(self.path));self.listener.listen(1)
        self.output=self.trace.open('w');self.thread=threading.Thread(target=self.serve,daemon=True);self.thread.start()
    def log(self,kind,**kwargs):
        self.seq+=1;self.counts[kind]=self.counts.get(kind,0)+1
        self.output.write(json.dumps({'sequence':self.seq,'monotonic_ns':time.monotonic_ns(),'kind':kind,'pending_sectors':len(self.pending),**kwargs})+'\n');self.output.flush()
    def option_reply(self,s,opt,typ,payload=b''):s.sendall(struct.pack('!QIII',REPLY,opt,typ,len(payload))+payload)
    def handshake(self,s):
        s.sendall(struct.pack('!QQH',MAGIC,OPTIONS,3));client=struct.unpack('!I',exact(s,4))[0]
        while True:
            magic,opt,length=struct.unpack('!QII',exact(s,16));assert magic==OPTIONS;payload=exact(s,length)
            if opt in (6,7):
                self.option_reply(s,opt,3,struct.pack('!HQH',0,self.size,1|4|8))
                self.option_reply(s,opt,3,struct.pack('!HIII',3,512,4096,32*1024*1024))
                self.option_reply(s,opt,1)
                if opt==7:return
            elif opt==1:
                s.sendall(struct.pack('!QH',self.size,1|4|8)+(b'' if client&2 else bytes(124)));return
            elif opt==2:self.option_reply(s,opt,1);raise EOFError
            elif opt==3:self.option_reply(s,opt,2,struct.pack('!I',0));self.option_reply(s,opt,1)
            else:self.option_reply(s,opt,0x80000001)
    def persist(self,ids):
        ids=sorted(ids);i=0
        while i<len(ids):
            first=ids[i];parts=[self.pending[first]];j=i+1
            while j<len(ids) and ids[j]==ids[j-1]+512 and len(parts)<2048:parts.append(self.pending[ids[j]]);j+=1
            data=b''.join(parts);done=0
            while done<len(data):done+=os.pwrite(self.fd,data[done:],first+done)
            i=j
        os.fsync(self.fd)
        for key in ids:del self.pending[key]
    def serve(self):
        try:
            s,_=self.listener.accept();self.conn=s;self.handshake(s);self.log('CONNECTED')
            while not self.stop:
                magic,flags,kind,handle,offset,length=struct.unpack('!IHHQQI',exact(s,28));assert magic==0x25609513
                assert offset+length<=self.size and length<=32*1024*1024,(kind,offset,length)
                body=exact(s,length) if kind==1 else b''
                with self.lock:
                    if self.stop:break
                    if kind==0:
                        data=bytearray(os.pread(self.fd,length,offset))
                        for pos in range(offset,offset+length,512):
                            if pos in self.pending:data[pos-offset:pos-offset+512]=self.pending[pos]
                        self.log('READ',offset=offset,length=length)
                    elif kind==1:
                        assert offset%512==0 and length%512==0
                        for i in range(0,length,512):self.pending[offset+i]=body[i:i+512]
                        self.log('WRITE',offset=offset,length=length,flags=flags)
                        if flags&1:self.persist(list(self.pending));self.log('FUA_DURABLE')
                    elif kind==3:self.persist(list(self.pending));self.log('FLUSH_DURABLE')
                    elif kind==2:self.log('DISCONNECT');break
                    else:
                        s.sendall(struct.pack('!IIQ',0x67446698,22,handle));continue
                    s.sendall(struct.pack('!IIQ',0x67446698,0,handle)+(data if kind==0 else b''))
        except (EOFError,ConnectionResetError,BrokenPipeError):pass
        except BaseException as e:self.error=repr(e);self.log('ERROR',error=self.error)
        finally:
            if self.conn:self.conn.close()
    def cut(self,policy='drop'):
        self.stop=True
        with self.lock:
            before=len(self.pending);persisted=[]
            if policy=='subset':
                persisted=[p for p in self.pending if int.from_bytes(hashlib.sha256(str(p).encode()).digest()[:4],'little')%2==0]
                self.persist(persisted)
            dropped=len(self.pending);self.log('POWER_CUT',policy=policy,pending_before=before,persisted_sectors=len(persisted),discarded_sectors=dropped)
            self.pending.clear()
            return {'policy':policy,'pending_sectors_before_cut':before,'sectors_persisted_at_cut':len(persisted),'sectors_discarded':dropped,'counts':dict(self.counts)}
    def close(self):
        self.stop=True
        if self.conn:
            try:self.conn.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        self.listener.close();self.thread.join(5)
        assert not self.thread.is_alive(),'NBD thread did not finish'
        os.close(self.fd);self.output.close();self.path.unlink(missing_ok=True)
        assert self.error is None,self.error
