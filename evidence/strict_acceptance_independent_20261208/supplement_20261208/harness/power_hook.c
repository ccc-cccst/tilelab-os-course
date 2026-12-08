#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>
__attribute__((noreturn)) void _exit(int status) {
    if(status==90) {
        if(getenv("OSLAB_FORCE_WRITEBACK")) {
            int image=open("/disk/fs.img",O_RDWR);
            if(image>=0) {
                // Force kernel dirty pages into the emulated device cache without
                // issuing fdatasync/fsync or a device cache FLUSH.
                if(syscall(SYS_sync_file_range,image,0L,0L,7)<0){}
                close(image);
            }
        }
        int fd=open("/dev/ttyS0",O_WRONLY|O_NOCTTY);
        if(fd>=0) {
            const char *point=getenv("OSLAB_CRASH_AT");char line[256];
            int n=snprintf(line,sizeof(line),"\n@@CUT@@ %s\n",point?point:"unspecified");
            if(write(fd,line,(size_t)n)<0){} close(fd);
        }
        for(;;)syscall(SYS_pause);
    }
    syscall(SYS_exit_group,status);__builtin_unreachable();
}
