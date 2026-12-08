#include "fs.h"
#include "protocol.h"
#include "scheduler.h"
#include "server.h"
static_assert(oslab::DATA_START == 199, "disk layout");
static_assert(oslab::INODE_COUNT * sizeof(oslab::DiskInode) == 64 * oslab::BLOCK_SIZE,
              "inode table capacity");
int main() { return 0; }
