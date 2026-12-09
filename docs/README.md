# TileLab 项目文档总索引（Documentation Index）

本索引整合了 **TileLab（并行图像处理与故障恢复系统）** 的工程架构文档、运行手册、全量验收证据以及课程报告，方便团队答辩、代码审查与 GitHub 仓库阅读。

---

## 1. 快速入口与运行指南
- **[项目主 README](../README.md)**：Windows (`start.ps1`) / Linux (`make all`) 启动方式、演示账号、基本操作与复现命令。
- **[英文运行与演示手册 (RUNBOOK_EN.md)](RUNBOOK_EN.md)**：答辩现场演示标准流程（高优插队、`kill -9`、Disk X-Ray、`fsck`、`kill -STOP` 推测执行）与测试命令。

## 2. 架构设计、接口契约与界面规范
- **[系统架构与源码定位 (ARCHITECTURE.md)](ARCHITECTURE.md)**：数据流图、图块状态机、`JNL2` 持久化替换流程、信号回收与各机制源码行级入口表。
- **[Stage 0 接口契约 (CONTRACTS.md)](CONTRACTS.md)**：4 KiB 磁盘布局、`DiskInode` / `Frame` ABI、调度/容错语义与各阶段验收门槛。
- **[前端界面设计说明 (UI_DESIGN.md)](UI_DESIGN.md)**：三视图布局、像素渲染与交互规范。

## 3. 验收测试与实验证据
- [2026-12-09 改进验收](IMPROVEMENTS_ACCEPTANCE_2026-12-09.md)：Group Commit、原子作业删除、存储故障提示、可恢复格式化和原生 PNG/JPEG。
- [公开证据范围](EVIDENCE.md)与[源码走读](CODE_WALKTHROUGH_ZH.md)。
- **[验收合并总表 (ACCEPTANCE.md)](ACCEPTANCE.md)**：涵盖独立严格验收、五项关键修补汇总、96 个 QEMU/KVM 掉电窗口、跨内核重启与双 IPC 累计 2 小时长测（24,552 个作业）。
- **[跨启动计时修复与补测验收 (TIMING_FIX_ACCEPTANCE_2026-12-08.md)](TIMING_FIX_ACCEPTANCE_2026-12-08.md)**：`OSJOB3` + `TimePoint` 时钟域修复、最新四策略调度（Aging 触发 432 次）、LRU 局部性曲线与 4K IPC 基准数据。
- **[阶段开发进度日志 (PROGRESS.md)](PROGRESS.md)**：Stage 0–4 逐阶段构建与验证记录。
- **最新实验图表目录**：[`evidence/boot-time-fix-20261208/figures/`](../evidence/boot-time-fix-20261208/figures/)（`cache-capacity.png`、`scheduling-policies.png`、`ipc-scaling.png`）。

## 4. 课程交付文档
- **[英文课程设计报告稿件 (COURSE_DESIGN_REPORT_EN.md)](COURSE_DESIGN_REPORT_EN.md)**：该稿对应 2026-12-08 冻结版本，包含（`OSJOB3`、`JNL2`、16 块保留空间、最新基准图表与 24,552 作业长测数据），需核对新实现、验收口径和团队信息，再整理到模板；尚不视为可直接提交的终稿。
