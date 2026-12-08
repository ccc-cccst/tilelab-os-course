#include "protocol.h"
#include "image.h"
#include <csignal>
#include <cstring>
#include <cstdlib>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <unistd.h>
using namespace oslab;
static void log(const std::string& text){const char* path=std::getenv("STRICT_FAULT_LOG");if(!path)return;int fd=open(path,O_WRONLY|O_CREAT|O_APPEND,0600);if(fd>=0){std::string row=std::to_string(getpid())+","+text+"\n";write_exact(fd,row.data(),row.size());close(fd);}}
int main(int argc,char** argv){if(argc!=4)return 120;int fd=std::stoi(argv[2]),memfd=std::stoi(argv[3]);signal(SIGPIPE,SIG_IGN);sigset_t mask;sigemptyset(&mask);sigprocmask(SIG_SETMASK,&mask,nullptr);if(prctl(PR_SET_PDEATHSIG,SIGKILL)<0||getppid()==1)return 121;
    uint8_t* shared=nullptr;if(memfd>=0){void* m=mmap(nullptr,SHM_BYTES*2,PROT_READ|PROT_WRITE,MAP_SHARED,memfd,0);if(m==MAP_FAILED)return 122;shared=static_cast<uint8_t*>(m);}
    std::string mode=std::getenv("STRICT_WORKER_MODE")?std::getenv("STRICT_WORKER_MODE"):"normal";Frame previous;Bytes previous_pixels;bool have_previous=false;
    try{for(;;){Frame task;read_exact(fd,&task,sizeof(task));Image in{task.width+2*task.radius,task.height+2*task.radius,Bytes(task.length)};if(shared)std::memcpy(in.pixels.data(),shared,in.pixels.size());else read_exact(fd,in.pixels.data(),in.pixels.size());auto out=process(in,Operation(task.operation),task.radius);Frame f=task;f.type=2;f.radius=0;f.length=out.pixels.size();f.checksum=crc32(out.pixels.data(),out.pixels.size());
        auto send=[&](Frame head,const Bytes& b,size_t n){if(shared)std::memcpy(shared+SHM_BYTES,b.data(),n);write_exact(fd,&head,sizeof(head));if(!shared)write_exact(fd,b.data(),n);};
        bool inject=(task.attempt&65535)==1&&mode!="normal";
        if(mode=="late_previous"&&have_previous&&inject){log("late_previous,intent,current="+std::to_string(task.tile)+",stale="+std::to_string(previous.tile));send(previous,previous_pixels,previous_pixels.size());log("late_previous,sent");usleep(300000);}
        if(inject&&mode!="late_previous"){
            log(mode+",intent,job="+std::to_string(task.job)+",tile="+std::to_string(task.tile)+",attempt="+std::to_string(task.attempt));
            if(mode=="bad_crc")f.checksum^=1;
            else if(mode=="wrong_attempt")f.attempt+=1000;
            else if(mode=="wrong_job")++f.job;
            else if(mode=="wrong_tile")++f.tile;
            else if(mode=="wrong_magic")f.magic^=1;
            else if(mode=="oversized")f.length=SHM_BYTES+1;
            else if(mode=="wrong_length"){f.length-=3;f.checksum=crc32(out.pixels.data(),f.length);}
            if(mode=="truncated"){send(f,out.pixels,out.pixels.size()/2);log(mode+",sent");_exit(0);}
            if(mode=="oversized"){write_exact(fd,&f,sizeof(f));}
            else send(f,out.pixels,mode=="wrong_length"?f.length:out.pixels.size());
            log(mode+",sent");
            if(mode=="duplicate"){usleep(20000);send(f,out.pixels,out.pixels.size());log(mode+",second_sent");}
            else {for(;;)pause();}
        } else send(f,out.pixels,out.pixels.size());
        previous=f;previous_pixels=out.pixels;have_previous=true;
    }}catch(const Error& e){if(shared)munmap(shared,SHM_BYTES*2);return e.code==EPIPE?0:3;}
}
