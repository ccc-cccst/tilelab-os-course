# 跨启动计时修复与补测验收

日期：2026-12-08（北京时间）。统一入口：[ACCEPTANCE.md](ACCEPTANCE.md)。

## 当前结论

四个跨内核负耗时反例已在修复版本上关闭，新增两个同内核重启场景也通过。
96 个虚拟机掉电窗口、存储切点矩阵、本地回归及 socket/shm 各一小时长测
均通过。最终审计重新读取了全部保存状态、逐作业校验记录和证据指纹，
未发现未关闭的产品失败，见[最终审计](../evidence/boot-time-fix-20261208/artifacts/final-audit.json)。

原轮次 **105 通过、4 失败**保留为历史事实。修复使用新的冻结版本和新的结果，
没有覆盖原始 FAIL，也不把不同版本的通过数累加。

## 修复行为

原缺陷把旧内核的单调起点与新内核的单调终点相减。新 `TimePoint` 同时保存
UTC Unix 毫秒、单调毫秒和内核 boot UUID，持久化格式升级为 OSJOB3。

| 字段／情形 | 行为 |
|---|---|
| `submitted/completed/start/end`、事件 `time` | UTC Unix 毫秒，供显示日期 |
| `*_monotonic`、`*_boot_id` | 保存原始时钟域，供核对 |
| `duration_ms` | 只有端点属于同一次启动且单调值顺序有效时才计算；其余为 `null` |
| 跨启动完成的作业 | `timing_status=cross_boot`，不估算总耗时 |
| 旧 OSJOB2 | 单调原值保留，UTC 和耗时未知；仍能恢复数据和未完成图块 |
| 恢复时仍为 RUNNING 的尝试 | 标记 SERVER_RESTART／HOST_REBOOT／LEGACY_RESTART；实际结束未观测，不用恢复时刻代填 |
| 已完成作业重开 | 保留原完成时间；完整有效的完成元数据不因启动而重写 |
| 墙钟倒退 | 同启动内耗时仍取单调时钟；提示时钟调整 |
| 看门狗、连接期限、会话过期及调度老化 | 继续使用实时单调时钟，未改成墙钟 |

浏览器显示未知历史和中断端点，未观测的中断尝试绘制为标记，不画成持续执行。
准入预算同时扩大到新格式的保守上界，包含每个尝试的两个时钟记录和两份元数据。
语义依据：[Linux clock_gettime](https://man7.org/linux/man-pages/man2/clock_gettime.2.html)。

## 已完成的同版本验证

| 检查 | 已执行结果 |
|---|---|
| 两个真实内核：socket/shm × 正常关机／突然掉电 | 4 组数据恢复、4 组时间契约通过；不同 boot UUID，旧 uptime 大于新 uptime |
| 相同内核：socket/shm × 突然掉电 | 2 组数据恢复、2 组时间契约通过；内核相同，boot UUID 不同 |
| 写缓存正反对照 | 2 通过：未同步数据丢失，已同步数据保留 |
| 自然／强制写回掉电 | 各 48，通过；含缓存开关、原子批写及真正 `free=0` 删除 |
| 本地时间域 | 同启动进程重启、模拟旧启动、OSJOB2 完成和运行中记录、墙钟 ±1 小时通过 |
| ASan/UBSan | 完整功能、时间域、HTTP ENOSPC／异常结果、双 IPC 确认强杀、27 个 EIO 隔离点通过 |
| 多种子混沌 | 20261207、20261208、42 三个种子 × 双 IPC；每种子 20 次因果确认的忙碌 Worker 强杀，保留唯一贡献、原优先级重派和独立参考 |
| 存储严格回归 | 942 个提交切点、510 个回放再中断切点；8 类损坏日志无写入拒绝；27 个普通 EIO 点通过 |
| 元数据边界 | 全部 67 元数据页、2,048 inode；修改页集合与独立整盘差分一致；满盘与保留块回归通过 |
| Edge | 旧格式未知时间、中断历史、Gantt 标记、390px 视口通过；4K 整图、6,083 物理块精确高亮、取消 6 个在途图块请求通过 |
| 四策略和缓存实验 | 四策略各三次；Aging 实际触发 432 次；普通作业平均周转 482.2→357.8ms；cache=4/8/16/32 命中率 66.19/80.07/91.45/98.53% |
| 当前 4K 全路径 | 六次独立输出 SHA 通过；每轮 514 事务、2,544 日志记录、2,570 屏障；有双长测背景负载，逐次数据见原始记录 |
| 当前 IPC 微基准 | socket/shm × 1/2/4/8 Worker × 三次，共 24 组 4K 模糊串行比对通过；另存两次 strace 和双 IPC 全路径独立参考 |

全路径约 1.1 秒，未据此宣称低于一秒或 shm 全路径显著优于 socket。
上述调度／缓存仅对应保存的有限到达和访问序列。

## 修复版本的持续负载

| 指标 | socket | shm |
|---|---:|---:|
| 单调时钟累计运行 | 3,600.33s | 3,600.76s |
| 墙钟起止（北京时间） | 13:31:58–14:47:33 | 13:32:00–14:47:36 |
| Server PID／重启次数 | 572／0 | 581／0 |
| 独立参考正确的作业 | 12,272 | 12,280 |
| 并发轮次 | 3,068 | 3,070 |
| 因果确认的忙碌 Worker 故障 | 59 | 59 |
| 空闲时备份恢复 | 383 | 383 |
| 轮次边界 Server fd 初值→末值 | 10→10 | 14→14 |
| 轮次边界 Server RSS 峰值 | 9,028KiB | 9,076KiB |
| 旁路采样捕捉的 Server RSS 峰值 | 267,756KiB | 269,096KiB |

合计 **24,552 个正确作业、118 次确认故障、766 次备份恢复**。四并发客户端、
12 份固定输入及三种算子，每八轮恢复空闲备份，检查唯一 COMMITTED 和 fsck。
完整压缩状态另逐条复核了 6,138 轮、110,428 次 Job 时间观测、994,431 次 Attempt
时间观测，未出现不同时钟域相减；这些观测包含历史记录的重复出现，不是独立作业数。

本轮墙钟跨度约 75 分钟，与单调累计值存在约 15 分钟间隙；只据单调时钟记录
认定累计活动运行满一小时，不将间隙算成额外负载，也不声称墙钟上全程无暂停。
Server 全程保持同一 PID。旁路资源采样覆盖其中 3,046 秒、305 个样本，不能称为
完整一小时 Worker 采样。其约 263MiB 瞬时峰值应与轮次边界约 9MiB 的峰值分开报告；
整镜像备份恢复会使用大缓冲区，未做独立堆剖析。有限序列和周期性清空历史不证明无限运行无泄漏。

[socket 原始汇总](../evidence/boot-time-fix-20261208/artifacts/socket-soak-results.json) ·
[shm 原始汇总](../evidence/boot-time-fix-20261208/artifacts/shm-soak-results.json) ·
[Worker 旁路资源](../evidence/boot-time-fix-20261208/artifacts/worker-resource-summary.json)。

## 版本、证据与复现

[冻结源码指纹](../evidence/boot-time-fix-20261208/manifest.json)覆盖本轮生产版本；
当前 16 个生产文件与 VM、长测冻结副本相同。本地各 Run 另记源码和二进制 SHA。
不同编译目录带来调试路径差异，主目录和冻结目录的代码／常量／数据段已逐字节
核对相同，原二进制仍分别保留。

- [跨内核结果](../evidence/boot-time-fix-20261208/artifacts/reboots-results.json)
- [同内核结果](../evidence/boot-time-fix-20261208/artifacts/same_kernel-results.json)
- [自然写回掉电](../evidence/boot-time-fix-20261208/artifacts/filesystem-results.json)
- [强制写回掉电](../evidence/boot-time-fix-20261208/artifacts/filesystem_writeback-results.json)
- [Edge 时间断言](../output/playwright/boot-time-fix-20261208/timing-gate.json)
- [Edge 4K 与磁盘断言](../output/playwright/boot-time-fix-20261208/patch-gate.json)
- [完整实验目录](../evidence/boot-time-fix-20261208/)
- [本轮重新生成的图表及逐项数据来源](../evidence/boot-time-fix-20261208/figures/sources.json)

在 `code` 目录执行 `make acceptance-test` 或 `make sanitizer-test` 可重跑本地门槛；
`make timing-test` 单跑时间域检查。VM 工具在本轮 `harness/`：先恢复专属运行时，
再依次执行 `vm_tests.py controls/filesystem/filesystem_writeback/reboots/same_kernel`；
一小时长测入口为 `soak.py socket 3600` 和 `soak.py shm 3600`。本轮 VM 需要
WSL root 访问 `/dev/kvm`，没有修改系统设备权限。运行时恢复和清理须按工具登记
的唯一临时路径进行，不删除共享环境。

## 测试入口修正与收尾

第一次 VM 启动因 KVM 权限未进入客体，原失败保存于 `artifacts/setup-kvm-permission/`。
第一次 ASan 时钟注入器在动态加载器初始化期间递归调用 dlsym，改为测试专用的
直接 clock_gettime 系统调用后重跑通过；原 FAIL、完整栈和压缩现场另存，未改写。
一次 WSL 空闲重启使 `/tmp` 运行时消失，作为环境准备失败保留，不计为产品通过。

VM 实际运行时已经归档并按 SHA-256 验证；释放原缓存后，再从归档解包启动
第二内核，完成 shm 反色、独立图像核验和 fsck，验证缓存也已释放。
各本地 Run 和长测的临时镜像已经释放，Server/Worker 已回收，匿名 memfd 已释放。
最终检查所有登记缓存的路径、进程命令、映射和句柄依赖均为空；详细释放量和
正式证据保留理由见[本轮收尾清单](../evidence/boot-time-fix-20261208/artifacts/campaign-cleanup.json)。
22 个登记根目录均已不存在：21 个有主动清理记录，tmpfs 共实测释放 3,265.52MiB；
另一个准备缓存随 WSL 空闲重启消失，只记录不存在，不推算释放量。磁盘缓存释放量为 0MiB。
主入口 `python3 -B tests/acceptance_receipt.py` 可重新核对当前生产文件和关键证据的 SHA，
不重新跑实验。本轮最终复核工具为 `harness/audit_current.py`。

范围限制：模型假设 512B 扇区原子；没有验证物理拔电、宿主 Windows/NTFS 掉电、
任意字节撕裂、初次格式化中断或无限时间运行。课程报告及答辩材料继续按用户要求暂缓。
