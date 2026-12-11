# TileLab：并行图像处理与故障恢复

Linux / C++17 核心，原生浏览器界面。支持真实多进程计算、自建 inode 文件系统、
图块优先级调度、故障重派、服务器续跑、LRU、整盘备份与恢复、磁盘透视及 fsck。
实现和逐阶段检查记录见 [docs/PROGRESS.md](docs/PROGRESS.md)。
所有验收记录统一从 [验收入口](docs/ACCEPTANCE.md) 查看，包括开发回归、独立验收和补充验收。

[控制台与配置说明](docs/CONFIGURATION.md)：管理员登录后点击“控制台”，按页签使用运行调优、14 项启动参数、磁盘工具和运行诊断；支持复制完整 PowerShell/Linux 启动命令。
直接打开 HTML 的样式与使用入口修复见 [使用说明](docs/CONFIGURATION.md#打开页面)。
组提交与使用闭环的最新验收见 [改进记录](docs/IMPROVEMENTS_ACCEPTANCE_2026-12-09.md)。
跨启动计时修复与此前补测见 [计时修复验收](docs/TIMING_FIX_ACCEPTANCE_2026-12-08.md)。

## 当前公开版本（2026-12-11）

当前源码包含账号切换隔离、图块高对比标签、自适应甘特图，以及四页签管理员控制台。
在线调优与 14 项启动参数的区别见 [配置说明](docs/CONFIGURATION.md)。
源码清单见 [公开版本指纹](evidence/public-source-20261211.json)。
演示录像、配音、剪辑工程、新增本机环境信息和完整验收附件继续仅保留本地。
仓库中的历史实验摘要只适用于其注明的冻结版本；发布检查不代表重跑全部实验。

## GitHub 仓库中的证据范围

仓库包含源码、测试、文档、图表、精简验收记录和必需的 2 MiB 满盘回归输入
`tests/fixtures/full-v2.img`。运行镜像、编译目录、VM 运行时归档、大型原始输出及
完整长测状态保留在本地，按 `.gitignore` 排除，不随 Git 推送。
验收记录中的原始证据路径和 SHA-256 对应本地完整实验目录；仅克隆仓库时，
`tests/acceptance_receipt.py` 需要补齐这些正式证据才能完成全量指纹核对。
构建程序和重新执行本地功能测试可从源码进行，不依赖已保存的完整实验结果。
公开摘要验证运行 `python3 -B tests/public_evidence.py`；资料范围见 [证据说明](docs/EVIDENCE.md)。
代码走读和答辩自查见 [源码讲解](docs/CODE_WALKTHROUGH_ZH.md)。

## 在这台 Windows 电脑上启动

在当前 `code` 目录打开 PowerShell：

```powershell
.\start.ps1
```

首次运行会编译程序并初始化 `state/disk.img`，随后打开浏览器访问
<http://localhost:8080>。终端保持运行，按 Ctrl+C 停止服务及其 Worker。
启动脚本默认使用 128 MiB 镜像、4 个进程、300 ms 演示延时、64 块缓存。
请通过服务地址使用完整应用。直接打开 `web/index.html` 只会显示带启动提示的界面预览，无法登录或处理作业。
已有浏览器窗口时，可加 `-NoBrowser` 只启动服务；自定义端口对应的访问地址会显示在终端中。

```powershell
.\start.ps1 -Port 8081 -Delay 0 -Ipc shm
```

## 在 Linux 中启动

依赖：Linux 系统调用接口、g++（支持 C++17）、make；测试额外需要 Python 3，
性能剖析需要 strace。PNG/JPEG 解码使用源码内附的固定版本 stb_image（MIT 许可），无需系统安装编解码库；界面不依赖 JavaScript 框架。

```bash
make all
./build/oslab --disk state/disk.img --disk-mb 128 --workers 4 \
  --port 8080 --delay 300 --cache 64 --ipc socket --speculative
```

CLI 的新镜像默认容量为 64 MiB。完整 RGB 原图、图块和结果会同时占用空间，
4K 图像建议使用 128 MiB。`--disk-mb` 只作用于新镜像，不会改变现有镜像容量。
容量不足时应看到明确错误；已有结果和文件系统分配状态仍须保持有效。
提交前会计入原图、全部图块、结果、元数据 COW 周转量和其他运行作业的剩余用量，
不足时返回 HTTP 507。普通分配保留 16 块；删除不需要新块，同尺寸或缩小的
`put_metadata` 覆写可以使用保留块。旧版 free=0 镜像也能删除文件回收空间。

## 演示账号与操作

| 账号 | 密码 | 权限 |
|---|---|---|
| alice | alice123 | 提交、查看和下载本人的作业 |
| bob | bob123 | 提交、查看和下载本人的作业 |
| admin | admin123 | 全局视图、终止 Worker、调度设置、备份、恢复、fsck |

每个标签页使用独立的会话令牌，可在同一浏览器中分别登录 Alice、Bob 和管理员。
这些账号用于本地课堂演示。服务绑定本机回环地址。

1. 生成示例图，或选择 PNG/JPEG/BMP 等浏览器能解码的图片。
2. 选择灰度、反色或 5×5 高斯模糊，以及普通/高优先级，提交。
3. 在画布查看真实处理后的像素；点击图块或使用编号选择器查看每次 Attempt。
4. 管理员终止一个忙碌 Worker，观察 PID 替换、原优先级重入队和重试历史。
5. 作业完成后下载 BMP。管理员工具可运行 fsck、查看磁盘块和文件 inode 索引。

内核直接支持 PNG、JPEG、RGB8 PPM/P6 和未压缩 24 位 BMP。浏览器直接上传这些格式，其他可解码格式再转换为 PPM。
透明图像取解码后的 RGB 通道。内部使用无填充 RGB8，图块边长 128，模糊 Halo 半径 2。
图片边长不超过 8,192，像素数不超过 24M。

执行记录使用 OSJOB3：显示时间为 UTC Unix 毫秒，耗时只比较同一内核启动内的
单调时钟。跨系统重启的总耗时及崩溃前未记录的结束时刻显示未知；旧 OSJOB2
仍可恢复，保留原始单调值，不把它们当作日期。计时回归可单独运行 `make timing-test`。

## 阶段验收与复现

```bash
make contracts                         # Stage 0 ABI / 布局契约
make test                              # 核心单元与 Stage 1–3 集成检查
make strict-storage-test               # 脏页全覆盖、提交/回放崩溃、满盘目录与 EIO
make acceptance-test                   # 全部功能 + 满盘/坏结果 + 三种子混沌
make chaos-test                        # 两种 IPC，各 8 个作业、10 次强杀和服务器崩溃
make sanitizer-test                    # 独立 ASan/UBSan 构建、全部检查及混沌测试
make benchmarks                        # 四策略三轮、缓存数据、4K IPC / strace / 全路径
```

性能测量一律关闭演示延时。缓存实验使用 48 文件、8,192 次固定热点访问序列；
调度实验预先生成图片、分批注入高优作业，并以 120 ms 阈值核验真实老化提权。
IPC 微基准包含
Halo、进程通信、计算、校验和拼接，另有含 HTTP 与自建文件系统的全路径测量。
指标定义、原始样本、源码 SHA-256、命令和环境存放在每轮 `evidence/` 子目录中。
各轮验收范围、最新补充状态与证据均见 [统一验收入口](docs/ACCEPTANCE.md)。
图表可用 `python tests/plot_metrics.py` 从最新完整四策略测量重新生成，需 matplotlib。

```bash
./build/oslab serial blur input.ppm reference.bmp
./build/oslab verify blur input.ppm downloaded.bmp
./build/oslab fsck state/disk.img        # 先停止占用该镜像的服务
```

`verify` 输出最大像素误差；自动化测试还比较独立 Python 参考图和 SHA-256。
fsck 使用独占镜像锁，服务运行时请使用管理员页面内的检查按钮。
提交发生 I/O 错误后，挂载会拒绝后续操作，状态中 `fs.needs_remount` 为 true；
停止并重新启动服务，先完成日志恢复。不会将该状态的内存 fsck 当作成功验收。

## 组提交、作业删除与异常提示

默认 `--group-tiles 4 --commit-wait-ms 2`，同一作业的有效图块在一个事务中提交，
只保存一次该组元数据。`--group-tiles 1` 可切回逐块对照；事件循环检查合并窗口，
不是硬实时响应保证。未持久化的组不会显示为完成，崩溃后重新计算缺失图块。

本人或管理员可删除已完成／失败且 Worker 已退出的作业，一次原子回收原图、
图块和最终结果；运行中的作业返回 409。已有备份保留其历史快照，恢复会带回备份内的作业。
发生不确定提交 EIO 后健康端点返回 503，界面显示存储故障并禁用相关操作；重启先恢复日志。

## 状态、备份与实验缓存

正式镜像 `state/disk.img` 和其备份 `state/disk.img.bak` 是用户数据，不会自动删除。
恢复备份要求作业全部结束；恢复会使备份之后创建的作业不再出现在当前镜像中。

自动化测试登记本轮专属 `/tmp/oslab-stage…` 目录。成功后先保存日志、输入、输出、
配置、源码指纹和逐作业结果，再停止并回收 Worker，清理镜像副本及匿名 memfd。
`cleanup.json` 分别记录磁盘和 tmpfs 释放量。失败时保留排障资料并登记清理触发条件。
不会按目录名或修改时间清理公共 `/tmp`、`/dev/shm`、其他项目或正式数据。

## 实现边界

当前支持单机、单服务端、多工作进程。事件循环串行提交磁盘事务，文件系统 API
使用互斥锁；没有宣称并发写盘或多读者并行。工作进程不接触磁盘镜像。
共享内存消除了像素载荷的 socket 传输，仍存在用户态 memcpy。
持久化时间保存 UTC、单调值及 boot_id；耗时只比较同一次启动的单调端点，跨启动总耗时显示未知。
实际断电、磁盘硬件故障和初次格式化中断不在已验证范围内。

设计及接口见 [docs/CONTRACTS.md](docs/CONTRACTS.md)，英文运行说明见
[docs/RUNBOOK_EN.md](docs/RUNBOOK_EN.md)。课程报告另行确认；已有报告稿件不视为最终交付。
