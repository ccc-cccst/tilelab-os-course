# 断电语义、跨系统重启与持续运行补充验收 · 2026-12-08

状态：**已完成**。结论：**未全部通过：跨启动时间字段存在缺陷**。

本轮按用户确认的范围覆盖独立虚拟机掉电语义；用户没有可远程断电的专用测试机，真实物理拔电保留为未覆盖项。本轮只改测试与验收记录，没有修补生产源码。

源码重新冻结于 `2026-12-08T12:05:42.8657576+08:00`，指纹见 [manifest.json](manifest.json)。本轮与前次快照的文件系统实现有变化，因此前次 129 个门槛的历史结果与本轮结果分开记录，不将它们相加冒充同一版本的全量结论。

| 门槛 | 通过 | 失败／状态 |
|---|---:|---:|
| 设备写缓存对照 | 2 | 0 |
| 自然写回掉电窗口 | 48 | 0 |
| 强制写回掉电窗口 | 48 | 0 |
| 跨内核数据与时间记录 | 4 | 4 |
| 当前源码单元回归 | 1 | 0 |
| socket 至少一小时持续负载 | 1 | 0 |
| shm 至少一小时持续负载 | 1 | 0 |


**版本边界**：收尾时主工作区又更新了 `include/fs.h`、`src/fs/fs.cpp`、`src/server/server.cpp`，新增 I/O 失败后的文件系统健康检查及 `needs_remount` 观测。新旧 `recover()`、`finish()` 和时钟代码逐段哈希一致，时间问题没有在这些改动中修复。本轮一小时与掉电结果仅归属于上述冻结快照，后续工作区版本没有再完整重跑；差异和当时文件副本见[版本差异审查](artifacts/workspace-drift-review.json)。

## 新发现：跨内核启动后出现负耗时

两种 IPC、正常关机和突然掉电四种组合的数据恢复、图像独立参考、fsck、Attempt 编号隔离均通过；**四种组合的时间字段检查均失败**。`CLOCK_MONOTONIC` 随内核启动重新计时，旧时间戳仍保留在作业元数据里，恢复代码用新启动的 `now_ms()` 结束旧 Attempt、完成旧 Job，造成负区间。该问题影响作业／Attempt 耗时、时间线与跨启动性能统计，当前观察到的图像数据保持正确。

- `reboot-socket-graceful/timing`：Job 2 提交 `13524ms`，完成 `3425ms`，相减为 **-10099ms**；还有 4 条负 Attempt 区间。
- `reboot-socket-powercut/timing`：Job 2 提交 `13346ms`，完成 `5662ms`，相减为 **-7684ms**；还有 0 条负 Attempt 区间。
- `reboot-shm-graceful/timing`：Job 2 提交 `13313ms`，完成 `1191ms`，相减为 **-12122ms**；还有 4 条负 Attempt 区间。
- `reboot-shm-powercut/timing`：Job 2 提交 `13323ms`，完成 `2500ms`，相减为 **-10823ms**；还有 0 条负 Attempt 区间。

原始反例见 [reboots-results.json](artifacts/reboots-results.json)；每例保留重启前状态、新旧 boot_id、内核版本、uptime、命令和完整恢复状态。代码定位：[单调时钟](snapshot/src/common.cpp)、[恢复与完成逻辑](snapshot/src/server/server.cpp)。

建议后续把持久化时间与调度时钟分开：记录 boot_id 和绝对时间，同一启动内用单调时钟计算耗时；跨启动中断的 Attempt 使用明确的中断状态或不可比较标记，避免直接相减。修复后重跑本轮四个时间门槛。

## 掉电模型与证据

本轮使用独立 QEMU/KVM 和 Linux `6.18.67-r0` → `6.12.121-r0` 客体，启动时核对 boot_id、uptime 和程序 SHA-256。客体使用 ext4 容器文件系统，内层仍是项目自己的 inode 文件系统。每次突然掉电冻结并强杀独立 QEMU，丢弃全部客体 RAM；实验 NBD 设备按 FLUSH/FUA 持久化约定保留稳定 backing，并丢弃或部分保留尚未同步的 512B 扇区。

两个设备对照首先证明：8 个未同步扇区（4KiB）在掉电后丢失，已同步的写在新内核里保留。自然写回的 48 例主要覆盖客体页缓存丢失；再补充 48 例 `sync_file_range` 写回调度，让未 FLUSH 的数据实际到达设备缓存，避免“部分保留策略一直没有脏数据可处理”。这项调度属于允许的操作系统写回，没有增加应用层 fsync。

强制写回矩阵共观察到 **368** 个待同步扇区，在断电时丢弃 **287** 个、按确定性策略保留 **81** 个。两轮矩阵覆盖原子批量写入的缓存关闭／开启，以及 `free=0` 删除，在数据写回前后、日志记录同步、提交头同步、应用部分 home 页、应用完成和日志清除等 8 个窗口切断。每例恢复后验证完整旧／新态、保留文件、块与 inode 计数、fsck。

来源与语义依据：[QEMU 启动方式](https://www.qemu.org/docs/master/system/linuxboot.html)、[NBD FLUSH/FUA 协议](https://github.com/NetworkBlockDevice/nbd/blob/master/doc/proto.md)、[sync_file_range 的写回与非持久化边界](https://man7.org/linux/man-pages/man2/sync_file_range.2.html)。本模型假设 512B 扇区原子，只执行明确列出的缓存保留策略；不声称覆盖物理介质内部撕裂、真实控制器掉电保护、宿主 Windows/NTFS 掉电或所有可能的写入排列。

原始结果：[设备对照](artifacts/controls-results.json)、[自然写回](artifacts/filesystem-results.json)、[强制写回](artifacts/filesystem_writeback-results.json)。每例目录中包含设备层请求顺序、切断前待同步量、保留／丢弃量、客体串口日志、两次启动信息和恢复状态。

## 持续运行

采用两个独立 Server，各保持同一个 PID，不用重启进程掩盖资源积累。每个 Server 为 4 个 Worker、128MiB 镜像、16 块缓存、100ms 图块演示延时、1800ms 看门狗，开启推测执行；调度为静态优先级。每轮四个并发客户端、三个账号，轮换 12 组固定输入、三种算子，所有下载结果与独立 Python 参考逐字节／SHA-256 比较，并检查每块唯一 COMMITTED。约每分钟交替注入忙碌 Worker SIGKILL、SIGSTOP／看门狗恢复；每八轮在空闲状态备份恢复，控制有限磁盘中的历史数据量。该工作负载验证持续服务与周期性恢复，不等同于无限保留历史作业。

- **socket**：真实运行 **3600.20s**，同一 Server PID `727`；12312 个作业逐个正确，3078 轮负载，384 次备份恢复，59 次确认恢复的故障；fd 初末 `10 → 10`，Server RSS 峰值 8284KiB。
- **shm**：真实运行 **3600.50s**，同一 Server PID `732`；12316 个作业逐个正确，3079 轮负载，384 次备份恢复，59 次确认恢复的故障；fd 初末 `14 → 14`，Server RSS 峰值 8680KiB。

完整逐作业记录、状态压缩流、固定输入／独立参考、故障因果链、Server RSS/fd 曲线和内核子进程核对位于 `snapshot/evidence/stagesupplement-soak-*`。额外的 Worker RSS/fd/memfd 旁路采样从主长测中段开始，明确保留其实际观察时长，不冒充完整一小时 Worker 采样。

## 复现与收尾

入口代码位于 [harness](harness/soak.py)：`prepare_vm.py`（依赖仅下载解压到私有目录）、`build_guest.py`、`nbd_cache.py`、`power_hook.c`、`guest_agent.py`、`vm_tests.py`、`soak.py`、`observe_resources.py`。软件版本、官方来源、哈希、虚拟机命令和 guest 镜像版本见 [环境清单](artifacts/vm-environment.json) 与 [镜像历史](artifacts/vm-build-history.json)。

初次环境对照发现精简客体未启用回环接口、较旧内核缺少自动加载 CRC32C 模块的入口；两处只修正了测试环境，并重新执行有效对照。原控制轮结果保留，不列为项目缺陷。

收尾审计已完成：5 个登记目录均已不存在，无活动依赖；累计释放 1754.79MiB tmpfs 内存缓存、0.00MiB 磁盘工作缓存。逐目录证明见 [清理记录](artifacts/supplement-cleanup.json)。正式输入、参考、逐作业记录、设备顺序、代码、软件版本与失败现场保留。

原 VM 缓存删除后，已从持久化归档重新解包，实际启动 Linux 6.12 客体并完成 shm 反色作业，独立参考和 fsck 再次通过；验证缓存也已释放。[归档恢复验证](artifacts/runtime-restore-results.json)。

记录更新时间：2026-12-08T13:12:05.102169+08:00。
