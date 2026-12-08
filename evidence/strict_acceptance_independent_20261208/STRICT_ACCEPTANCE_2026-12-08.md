# 严格验收记录 · 2026-12-08

> **补充验收（已完成）：未全部通过：跨启动时间字段存在缺陷。** 已新增虚拟机掉电、跨内核重启与一小时持续负载检查；详情见[补充验收记录](supplement_20261208/SUPPLEMENT_ACCEPTANCE_2026-12-08.md)。下方 129 项是前一轮既定范围的历史结果。


结论：**最新冻结版本通过本轮完整验收矩阵，129 个分组门槛通过，0 失败。** 验收不修改主项目源码。开始时旧快照复现的失败保留在相邻 `strict_acceptance` 目录；检测到主工作区更新后，已对本目录的最新快照重新执行验收。

版本冻结于 `2026-12-08T11:34:13.1324407+08:00`，共 46 个文件，指纹见 [manifest.json](manifest.json)。收尾重新计算 SHA-256：快照未改变，主工作区的 `include/`、`src/`、`web/` 与通过验收的版本完全一致。主线程随后修改的测试、构建脚本和文档单独列在 [final-audit.json](artifacts/final-audit.json)，这些后续变更本身不在本轮结论中。

| 门槛（脚本阶段名） | 通过 | 失败 |
|---|---:|---:|
| filesystem | 42 | 0 |
| injection | 20 | 0 |
| baseline | 1 | 0 |
| causal | 10 | 0 |
| business | 18 | 0 |
| disk | 10 | 0 |
| submission | 20 | 0 |
| steady | 2 | 0 |
| performance | 1 | 0 |
| browser | 4 | 0 |
| benchmarks | 1 | 0 |

## 核心证据

- 文件系统：六种操作（创建、覆写、目录创建、删除、原子批量写入、物理 `free=0` 删除）× 缓存关闭／开启；每个 `pwrite`、`fdatasync` 调用前后注入进程退出，共 **424 个崩溃切点**，均验证旧态／新态原子性、保留文件内容、块数、inode 数和 fsck。另有 110 个代表性 EIO 切点、12 个短写测试。完整逐例表在 [matrix.json](snapshot/evidence/stagestrict-filesystem-20261208-114934-519/matrix.json)。这项测试不模拟扇区撕裂或掉电后主机缓存丢失。
- 物理满盘：用可通过 fsck 的旧格式满盘镜像确认 `free=0`，删除成功、保留文件正确。普通写入与扩容不能侵占 16 个保留块；同尺寸元数据覆写和删除可完成；分配失败回滚后没有空闲块缓存残留。
- 服务端：两种 IPC 下分别注入 CRC、Attempt、Job、Tile、魔数、超长、错误长度、截断、重复、上一图块迟到结果，共 20 组。验证实际注入记录、拒绝／重试、唯一 COMMITTED 记录和独立 Python 图像参考。
- 业务崩溃：提交、图块＋元数据、整图＋完成元数据这三种原子事务，各在提交头写前、写后、事务同步完成后切断，两种 IPC 共 18 组。重启后输出与独立参考一致、状态和执行历史一致；提交未提交时路径回收且 ID 不前进。注入崩溃导致 HTTP 回复前断连属于预期现象。
- 空间耗尽：双 IPC 的真实 2MiB 镜像准入拒绝、活跃作业空间保护；原图／图块／元数据／整图四个分配阶段各双 IPC 的 ENOSPC 注入，验证失败真实触发、部分文件回滚、缓存一致、同伴作业完成、重启后保持失败状态。另有 20 组低剩余空间提交检查。
- 故障恢复：五个固定种子 × 两种 IPC，共 **100 次有因果证据的忙碌 Worker 强杀**。每次记录被冻结的 PID／Job／Tile／Attempt、内核停止状态、退出事件、重入队和旧 PID 消失。10 次服务端崩溃恢复后，80 个作业、1080 个图块逐像素／SHA-256 正确，已提交图块未重算，进程池与内核子进程集合一致。
- 连续并发：每种 IPC 约 30 秒，合计 227 个作业验证，文件描述符数量保持稳定，Worker 不异常更替。该有限时长测试不等同于长期内存稳定性证明；ASan 的 RSS 增长保留在原始采样中，没有据此宣称内存恒定。
- 真实浏览器：独立 Edge 会话登录、上传、灰度画布 16 点独立像素抽查、完成后一次整图请求、50 个原图物理块精确高亮、真实下载与独立参考 SHA-256 一致；没有页面控制台 error。截图：[browser-verified.png](output/playwright/browser-verified.png)，交互与断言：[browser-cli.log](artifacts/browser-cli.log)。使用 [Playwright 技能](C:/Users/c/.codex/skills/playwright/SKILL.md)。

## 实验与性能

六轮 3840×2160 灰度全路径（socket、shm 各三轮，优化构建、4 Worker、延时 0）实测 **1041.7–1062.5ms**，六份输出 SHA-256 相同。每轮 514 次事务、2544 条 journal records、2570 次同步，平均约 4.95 条记录／事务。[逐轮数据](snapshot/evidence/stagestrict-performance-v2-20261208-114214-4369/performance.json)。结果尚未稳定低于 1 秒，本轮全路径中两种 IPC 差别也很小，不能据此声称 SHM 明显胜出。

四种调度策略各三轮，Aging 共真实触发 **432** 次；有限高优先级到达序列验证等待差异，不将它描述为无限输入流下的饥饿证明。缓存固定访问序列实测：**4块=66.19%、8块=80.07%、16块=91.45%、32块=98.53%**。原始样本、实际到达时间和配置保存在 [调度与缓存证据](snapshot/evidence/stagestrict-benchmark-evidence-20261208-114815-508/scheduling-summary.json)。

## 收尾与复现

全部 50 个登记的临时目录已检查，均已不存在；测试服务器和 Worker 已退出，独立浏览器会话已关闭。已记录的释放量分别为：tmpfs 内存 2062.77MiB，磁盘临时缓存 0.00MiB，失败镜像无损压缩实测额外释放 892.05MiB。中断的控制轮临时目录在本次审计开始前已不存在，其释放量无法追溯，未计入统计；前一次审计中未落盘的压缩释放量也未计入。压缩过程核对完整解压 SHA-256，正式失败证据、输入、输出、日志、代码、配置和逐回合结果保留。[清理与最终审计](artifacts/final-audit.json)。未触碰其他实验的 `/tmp`、`/dev/shm` 或主项目正式镜像。

复现时在本目录使用 WSL Ubuntu：

```bash
python3 harness/build.py
python3 harness/strict.py baseline
python3 harness/strict.py filesystem
python3 harness/strict.py injection
python3 harness/extended.py causal
python3 harness/extended.py steady
python3 harness/latest.py business
python3 harness/latest.py disk
python3 harness/latest.py submission
python3 harness/latest.py performance
python3 harness/latest.py benchmarks
```

浏览器入口与逐步命令见 `harness/ui_server.py`、`harness/pw.ps1`、`harness/browser-*.js`、`artifacts/browser-cli.log`；每次复现使用独立会话和端口。验收工具的两轮控制逻辑错误（HTTP 预期断连处理、旧事务命名）已经保留原始记录并修正；它们与产品失败分开，最终 18 例业务矩阵全部重新执行通过。

本结论适用于上述可复现的单机进程崩溃与功能边界。真实断电、磁盘硬件故障、初次格式化中断、跨内核重启、长期运行和其他浏览器没有被本轮测试证明。
