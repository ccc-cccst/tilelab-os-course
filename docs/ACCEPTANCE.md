# 验收记录（合并总表）

合并日期：2026-12-08（北京时间）。统一位置：`code/docs/ACCEPTANCE.md`。

## 当前改进轮（2026-12-09）

组提交、原子作业删除、存储故障提示、可恢复格式化、PNG/JPEG 及公开证据入口已完成。
当前源码的完整验收与 sanitizer 检查通过，4K 组提交六次为 484–499ms；
原始样本、源码指纹、失败夹具修正与边界见 [本轮验收](IMPROVEMENTS_ACCEPTANCE_2026-12-09.md)。
此前的 VM／长测数字保留为历史版本结果，不自动沿用为新版本验证。

## 历史合并结论

**跨启动计时缺陷已修复，本轮限定范围的门槛全部通过。** 四个原跨内核计时反例及两个新增同内核重启场景通过；96 个虚拟机掉电窗口、存储矩阵、ASan/UBSan、浏览器和实验回归均重跑通过。socket/shm 各按单调时钟累计运行 3,600 秒，共校验 **24,552 个正确作业、118 次确认故障、766 次备份恢复**；墙钟存在间隙，不声称全程无暂停。当前版本、详细口径及证据见[计时修复验收](TIMING_FIX_ACCEPTANCE_2026-12-08.md)。

本页保留各轮版本与统计口径。历史补充轮 **109 个分组检查，105 通过、4 失败**的原始失败继续保留；早期 **129 通过、0 失败**属于另一冻结版本，不能与修复轮累加成当前通过总数。详细记录、冻结源码和复现工具继续保留，见各节链接。

初次路径合并时（本次计时修复之前），只读核对开发侧清单中的 **16 个生产文件，SHA-256 全部一致**。当时已有提交 EIO 后的挂载隔离修补，但尚未对其完整重跑 VM 和长测。该次路径合并本身没有修改生产代码或新增实验结果；后续修复与新实验另记于首行。

## 各轮版本与完整记录

| 轮次 | 版本／记录时间（北京时间） | 结果及适用范围 | 完整记录与指纹 |
|---|---|---|---|
| 计时修复与新补测 | 生产源码冻结于 13:31；长测完成于 14:47，最终审计随后完成；文档和测试工具另记指纹 | 原 4 个计时反例关闭，新增 2 个同内核重启场景通过；96 个 VM 掉电窗口、本地门槛及双 IPC 各累计一小时长测通过 | [详细记录](TIMING_FIX_ACCEPTANCE_2026-12-08.md) · [源码指纹](../evidence/boot-time-fix-20261208/manifest.json) · [最终审计](../evidence/boot-time-fix-20261208/artifacts/final-audit.json) |
| 独立严格验收 | 源码冻结于 11:34:13 | 129 个分组门槛通过、0 失败；覆盖当轮进程崩溃、文件系统、服务端异常结果、满盘、浏览器和实验 | [详细记录](../evidence/strict_acceptance_independent_20261208/STRICT_ACCEPTANCE_2026-12-08.md) · [源码指纹](../evidence/strict_acceptance_independent_20261208/manifest.json) · [最终审计](../evidence/strict_acceptance_independent_20261208/artifacts/final-audit.json) |
| 独立补充验收 | 源码冻结于 12:05:42；记录完成于 13:12:05 | 105 通过、4 失败；虚拟机掉电、跨内核数据恢复及 socket/shm 各一小时负载已执行完毕，跨启动计时未通过 | [详细记录](../evidence/strict_acceptance_independent_20261208/supplement_20261208/SUPPLEMENT_ACCEPTANCE_2026-12-08.md) · [源码指纹](../evidence/strict_acceptance_independent_20261208/supplement_20261208/manifest.json) · [最终审计](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/supplement-final-audit.json) |
| 开发侧后续回归 | 逐项索引生成于 12:46:35 | 所列回归通过；包含增量日志、满盘删除、EIO 后挂载隔离和课程要求 2.1–2.6 的逐项复核；不包含后续版本的完整虚拟机补测 | [详细记录](ACCEPTANCE_AUDIT_2026-12-08.md) · [逐项索引及生产指纹](../evidence/strict-requirements-acceptance-20261208.json) |

历史补测收尾时，主工作区相对其冻结版改动了 `include/fs.h`、`src/fs/fs.cpp`、`src/server/server.cpp`，加入 poisoned 挂载入口检查、析构刷盘限制及 `needs_remount` 观测。当时的时钟代码和 `recover()`、`finish()` 哈希未变，故当时仍判计时未修复。原始[版本差异审查](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/workspace-drift-review.json)保留；本次计时修复另有新指纹与通过结果。

历史详细记录里的“当前版本”“尚未执行”等表述均指各自记录时点。持续负载、虚拟机掉电和跨内核重启的后续覆盖，以本页及补充记录为准；历史记录原文保留。

## 五项修补与功能验收汇总

| 用户指出的问题 | 修补后的行为 | 已保存的验证结果 |
|---|---|---|
| 满盘导致删除、回滚或运行中作业失败 | 普通分配保留 16 块；删除通过目录 redo journal 回收，无须申请 COW 目录块；提交前预算原图、图块、最终图、索引及活动作业需求；原图与初始元数据原子提交 | 独立轮真实 `free=0` 删除、20 组低剩余空间提交及 10 组全路径空间边界通过；开发后续轮在 cache=0/1/64 下验证真正满盘、多页目录删除和间接索引回收 |
| ENOSPC 回滚遗留作废的脏缓存 | 回滚后清除所有空闲块缓存项；事务内释放块在提交前隔离，防止后续写覆盖旧数据 | 真正中途分配失败后旧文件、块数、inode 和 fsck 正确；空闲块缓存项与脏项均为 0，紧接 sync 不再刷写废块 |
| 每图块重复保存及全量元数据日志拖慢全路径 | 派发不保存整份 job.meta；图块与完成记录批量提交；JNL2 记录变化页并兼容 JNL1；后续加入修改点登记和同块日志吸收 | 后续回归中，同批重复覆写只记 4 个不同元数据页；11 页大目录删除末项只记 5 个变化页。4K 每轮 514 个事务、2,544 条日志、2,570 次持久化屏障，性能口径见下文 |
| 调度与缓存图不能体现机制 | 固定热点／温数据／冷数据访问序列；高优作业分批到达，Aging 阈值设为 120ms | cache=4/8/16/32 命中率为 66.19% / 80.07% / 91.45% / 98.53%；四策略各三轮，Aging 共实际触发 432 次，开发侧普通作业平均周转 506.3→361.5ms |
| X-Ray 未联动物理块、大图完成后仍逐块加载 | 选择 inode 后高亮其物理块；完成作业每次选择直接请求一次整图，取消在途图块请求 | 独立 Edge 核验 16 个画布像素、50 个原图块及下载 SHA；开发侧核验 final.bmp 的 6,083 个物理块全部高亮、其他块无误高亮，运行至完成取消 6 个延迟请求；390px 视口和页面错误检查通过 |

上述修补的具体实现、旧失败及通过轮次见[开发验收记录](ACCEPTANCE_AUDIT_2026-12-08.md)；独立断言与证据见[独立验收记录](../evidence/strict_acceptance_independent_20261208/STRICT_ACCEPTANCE_2026-12-08.md)。图表只说明已执行的有限访问／到达序列，不据此宣称无限输入下不会饥饿。

## 故障与一致性验收汇总

| 检查 | 独立冻结轮结果 | 开发后续轮结果／边界 |
|---|---|---|
| 文件系统提交与恢复崩溃 | 六种操作、缓存开／关，共 424 个系统调用前后切点；完整旧／新态、保留文件、计数和 fsck 通过 | 942 个提交切点、510 个回放再中断切点通过；8 类损坏日志拒绝且不写盘。两列属于不同版本，分别保留计数 |
| I/O 故障与短写 | 110 个代表性 EIO 点、12 个短写用例通过 | 发现提交 EIO 后可访问未提交内存状态的缺陷，修补后 16 个操作 API 拒绝 poisoned 挂载；普通与 ASan/UBSan 各 27 个 EIO 点通过 |
| 元数据覆盖 | 对实际操作的块／inode 状态和冷重挂载核对 | 全部 67 个元数据页、2,048 个 inode 槽位冷重挂载及整盘差分通过 |
| 伪造、迟到与重复结果 | socket/shm 共 20 组，含 CRC、Attempt、Job、Tile、魔数、超长、长度、截断、重复及上一图块迟到；拒绝／重试、唯一 COMMITTED 和独立图像参考均通过 | 后续六类异常结果回归通过；首结果前崩溃验证 attempt epoch 不复用 |
| 服务端业务事务中断 | 提交、图块＋元数据、整图＋完成记录三类事务，双 IPC 共 18 组；重启后结果、执行历史与路径／ID 原子性通过 | HTTP 准入及四阶段 ENOSPC 注入通过；真实容量耗尽由小镜像与 FS 满盘用例另行证明 |
| Worker 故障与进程回收 | 五种子×双 IPC，100 次因果确认的忙碌 Worker 强杀；80 作业、1,080 图块逐像素／SHA 正确 | 后续轮 20 次确认强杀，40 份保存输出重新逐字节核对；稳定后内核子进程集合等于四个空闲 Worker，无遗留 Z |
| 功能与 sanitizer | 完整 ASan/UBSan 回归通过 | 后续完整 ASan/UBSan 集成通过；不将 SIGKILL 后无法执行的退出泄漏检查算作通过 |

进程退出切点仍保留宿主页缓存，不等同于掉电。虚拟机层面的缓存丢失另由下一节覆盖。

## 历史补充轮：虚拟机掉电与跨内核重启

按用户确认的范围使用独立 QEMU/KVM：旧客体 Linux 6.18.67 启动后，重启到 Linux 6.12.121，逐例核对不同 boot_id、uptime 及同一程序 SHA-256。突然掉电时冻结并强杀 QEMU，丢弃客体 RAM；实验 NBD 设备按 FLUSH/FUA 约定保存稳定数据，对未同步的 512B 扇区执行丢弃或确定性部分保留。

| 补测门槛 | 通过 | 失败 |
|---|---:|---:|
| 设备写缓存正向对照 | 2 | 0 |
| 自然写回掉电窗口 | 48 | 0 |
| 强制写回掉电窗口 | 48 | 0 |
| 跨内核数据恢复 | 4 | 0 |
| 跨内核时间字段 | 0 | 4 |
| 冻结版单元回归 | 1 | 0 |
| socket 一小时持续负载 | 1 | 0 |
| shm 一小时持续负载 | 1 | 0 |
| **本轮合计** | **105** | **4** |

设备对照证明未同步的 4KiB 会丢失、已同步数据冷启动后保留。96 个掉电窗口涵盖缓存开／关的原子批量写入与 `free=0` 删除；强制写回轮实际观察到 368 个待同步扇区，其中丢弃 287 个、部分保留 81 个。恢复后的完整旧／新态、保留文件、块与 inode 数、fsck 均通过。

原始结果：[设备对照](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/controls-results.json) · [自然写回](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/filesystem-results.json) · [强制写回](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/filesystem_writeback-results.json)。模型假设 512B 扇区原子，不覆盖扇区内字节撕裂、真实物理拔电、宿主 Windows/NTFS 掉电或所有写入排列。

### 原始失败：跨启动负耗时（后续修复轮已关闭）

`now_ms()` 使用 `steady_clock`，持久化的提交／开始时间属于旧内核；恢复和完成时使用新内核的单调时钟，两者相减会得到负数。

| 场景 | Job 提交（ms） | Job 完成（ms） | 耗时（ms） | 负 Attempt 区间数 |
|---|---:|---:|---:|---:|
| socket 正常关机后重启 | 13,524 | 3,425 | -10,099 | 4 |
| socket 突然掉电后重启 | 13,346 | 5,662 | -7,684 | 0 |
| shm 正常关机后重启 | 13,313 | 1,191 | -12,122 | 4 |
| shm 突然掉电后重启 | 13,323 | 2,500 | -10,823 | 0 |

四个场景的图像独立参考、fsck、数据恢复与 attempt epoch 隔离均通过。缺陷影响 Job／Attempt 耗时、时间线及跨启动统计；本轮未观察到图像损坏。原始反例、两次启动信息及恢复状态见[跨内核结果](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/reboots-results.json)。

原关闭条件为修复时钟域，再重跑四个计时与数据门槛。本次后续修复轮已经执行并通过，另加同内核重启、旧格式兼容及墙钟调整检查，见[修复记录](TIMING_FIX_ACCEPTANCE_2026-12-08.md)。上表保留历史失败值。

## 历史补充轮：持续运行结果

每种 IPC 独立保持同一 Server PID、四个 Worker；128MiB 镜像、cache=16、图块延时 100ms、看门狗 1800ms、推测执行开启、静态优先级。四个并发客户端、三个账号，轮换 12 组固定输入和三种算子；每份结果与独立 Python 参考逐字节／SHA-256 核对，并检查每块唯一 COMMITTED。

| 指标 | socket | shm |
|---|---:|---:|
| 实际连续运行 | 3,600.20s | 3,600.50s |
| 同一 Server PID／重启次数 | 727／0 | 732／0 |
| 逐个验证正确的作业 | 12,312 | 12,316 |
| 并发负载轮次 | 3,078 | 3,079 |
| 确认并恢复的忙碌 Worker 故障 | 59 | 59 |
| 空闲时备份恢复 | 384 | 384 |
| Server fd 初值→末值 | 10→10 | 14→14 |
| Server RSS 峰值 | 8,284KiB | 8,680KiB |

合计 **24,628 个正确作业、118 次确认故障、768 次备份恢复**。故障约每分钟交替注入 SIGKILL 和 SIGSTOP／看门狗恢复；每八轮备份恢复限制历史数据占用，因此验证的是持续服务及周期性恢复，不是无限保留作业历史。Server 资源采样覆盖全程；额外 Worker RSS/fd/memfd 旁路采样从中段开始，不能称为完整一小时 Worker 采样。

汇总与原始逐作业记录入口：[socket 结果](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/socket-soak-results.json) · [shm 结果](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/shm-soak-results.json) · [详细参数、故障因果链与原始记录位置](../evidence/strict_acceptance_independent_20261208/supplement_20261208/SUPPLEMENT_ACCEPTANCE_2026-12-08.md)。此前两次约 30 秒、合计 227 个作业的独立测试作为历史记录保留，不替代本轮一小时结果。

## 4K 性能与实验口径

以下各轮均单独保留，不能混为同一版本的重复样本。全路径为 3840×2160 灰度、四 Worker、cache=16、delay=0，从 HTTP 提交到观察完成，排除客户端生成图片；镜像位于 WSL2/tmpfs，不能代表物理硬盘同步延迟。

| 轮次 | socket（ms） | shm（ms） |
|---|---|---|
| 开发侧首轮优化后 | 1,082.7 / 1,076.9 / 1,088.6 | 1,154.2 / 1,101.2 / 1,053.3 |
| 独立冻结轮 | 双 IPC 六次总体范围 1,041.7–1,062.5；逐次对应见原始数据 | 同左 |
| 开发侧增量日志轮 | 1,078.8 / 1,042.5 / 1,046.1 | 1,057.5 / 1,032.9 / 1,043.7 |

各轮输出均按记录核对；每次 514 事务、2,544 条日志、2,570 次屏障。**尚未稳定低于一秒，且全路径没有证明 shm 明显优于 socket。** 旧 5,792ms 样本口径不同，不能直接用于倍数比较；开发侧同口径优化前仅一个 4,371.2ms 样本，约四倍提升仍有采样限制。详细样本及调度／缓存图表来源见[开发记录](ACCEPTANCE_AUDIT_2026-12-08.md)和[独立记录](../evidence/strict_acceptance_independent_20261208/STRICT_ACCEPTANCE_2026-12-08.md)。

## 收尾、未覆盖项与复现

| 范围 | 收尾状态与保留证据 |
|---|---|
| 计时修复轮 | 22 个登记缓存根目录均不存在，命令／映射／句柄无依赖；其中 21 个有清理记录，tmpfs 实测释放 3,265.52MiB、磁盘缓存释放 0MiB；另一个准备缓存随 WSL 空闲重启消失，未推算释放量。VM 运行时、失败注入器现场和所有结果已持久保存。[本轮收尾](../evidence/boot-time-fix-20261208/artifacts/campaign-cleanup.json) |
| 开发侧登记运行 | 服务与 Worker 已回收，临时缓存已清理或核验不存在；逐轮清理及归属不明目录的观察事实保留。[资源审计](../evidence/final-audit.json)只覆盖登记任务，不代替功能验收 |
| 独立冻结轮 | 50 个登记目录均已不存在；tmpfs 释放 2,062.77MiB、磁盘工作缓存 0.00MiB，失败镜像无损压缩另释放 892.05MiB；正式失败证据保留。[最终审计](../evidence/strict_acceptance_independent_20261208/artifacts/final-audit.json) |
| 独立补充轮 | 5 个登记目录均已不存在，无活动依赖；tmpfs 释放 1,754.79MiB、磁盘工作缓存 0.00MiB。输入、独立参考、逐作业结果、故障顺序、软件版本和失败现场保留。[清理记录](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/supplement-cleanup.json) |
| 补测复现环境 | VM 运行时已归档；清理原缓存后，从归档重新解包并启动 Linux 6.12，完成 shm 反色、独立参考及 fsck 检查；验证缓存也已释放。[归档恢复验证](../evidence/strict_acceptance_independent_20261208/supplement_20261208/artifacts/runtime-restore-results.json) |

仍未覆盖：真实物理断电、宿主系统掉电、硬件 I/O 故障、初次格式化中断、任意字节撕裂写入及更长期持续运行。用户确认先做虚拟机掉电语义，因此这些项目没有被标成已验收。修复版的 VM 矩阵和长测已完成，时间与资源口径见新记录。课程报告和答辩材料按用户要求继续暂缓。

在 `code` 目录执行 `python3 -B tests/acceptance_receipt.py`，按统一索引校验当前修复轮的生产指纹和保存证据；本轮未完成时明确拒绝给出通过。该命令不重新执行整套运行时验收。旧开发侧验证器为历史模式 `--historical-development`，须在匹配的冻结工作区使用，不把旧结果套到新代码。独立轮复现命令见[对应记录](../evidence/strict_acceptance_independent_20261208/STRICT_ACCEPTANCE_2026-12-08.md)，修复轮入口见[计时修复记录](TIMING_FIX_ACCEPTANCE_2026-12-08.md)。

- [机器可读的统一路径索引](../evidence/acceptance-index.json)
- [开发阶段进度](PROGRESS.md)
- [独立验收工具、冻结源码与原始证据](../evidence/strict_acceptance_independent_20261208/)
- [补测工具、冻结源码与原始证据](../evidence/strict_acceptance_independent_20261208/supplement_20261208/)

原始记录中的 FAIL、ABORTED、控制环境错误和后续 resolution 继续保留，不通过合并改写为 PASS。后续修复或复测应同时更新本页结论、对应版本和详细证据。
