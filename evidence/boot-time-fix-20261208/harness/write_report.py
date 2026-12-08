#!/usr/bin/env python3
"""Progress/final addendum; original 129-gate evidence stays versioned."""
import datetime,hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';BUNDLE=ROOT.parent
def load(p,default=None):
    for _ in range(3):
        try:return json.loads(p.read_text(encoding='utf-8-sig'))
        except (FileNotFoundError,ValueError):time.sleep(.01)
    return default
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
final='--final' in sys.argv
rows=[];table=[]
for phase,title in [('controls','设备写缓存对照'),('filesystem','自然写回掉电窗口'),('filesystem_writeback','强制写回掉电窗口'),('reboots','跨内核数据与时间记录')]:
    values=load(ART/(phase+'-results.json'),[]);rows+=values;table.append(f"| {title} | {sum(r['pass'] for r in values)} | {sum(not r['pass'] for r in values)} |")
unit=load(ART/'current-unit-results.json',{});table.append(f"| 当前源码单元回归 | {int(unit.get('pass',False))} | {int(unit and not unit.get('pass'))} |")
soaks=[]
for ipc in ('socket','shm'):
    done=load(ART/(ipc+'-soak-results.json'))
    if done:
        soaks.append(done);table.append(f"| {ipc} 至少一小时持续负载 | {int(done['pass'])} | {int(not done['pass'])} |")
    else:
        p=load(ART/(ipc+'-soak-progress.json'),{});table.append(f"| {ipc} 至少一小时持续负载 | 进行中：{p.get('elapsed_seconds',0)/60:.1f} 分钟 | — |")
if final:
    assert len(soaks)==2 and all(s['pass'] and s['elapsed_seconds']>=3600 for s in soaks),'full real-time hour has not completed successfully'
    assert len(load(ART/'filesystem-results.json',[]))==48 and len(load(ART/'filesystem_writeback-results.json',[]))==48
    assert len(load(ART/'reboots-results.json',[]))==8 and unit.get('pass')
env=load(ART/'vm-environment.json',{});manifest=load(ROOT/'manifest.json',{})
reboots=load(ART/'reboots-results.json',[]);timing=[r for r in reboots if r['case'].endswith('/timing')]
examples=[{'case':r['case'],**x} for r in timing for x in r['details'].get('negative_cross_boot_intervals',[])]
wb=load(ART/'filesystem_writeback-results.json',[]);pending=sum(r['details'].get('cut',{}).get('pending_sectors_before_cut',0) for r in wb);lost=sum(r['details'].get('cut',{}).get('sectors_discarded',0) for r in wb);partial=sum(r['details'].get('cut',{}).get('sectors_persisted_at_cut',0) for r in wb)
failed=[r['case'] for r in rows if not r['pass']]
verdict='未全部通过：跨启动时间字段存在缺陷' if failed else '通过' if final else '验收进行中'
st='已完成' if final else '进行中'
text=f'''# 断电语义、跨系统重启与持续运行补充验收 · 2026-12-08

状态：**{st}**。结论：**{verdict}**。

本轮按用户确认的范围覆盖独立虚拟机掉电语义；用户没有可远程断电的专用测试机，真实物理拔电保留为未覆盖项。本轮只改测试与验收记录，没有修补生产源码。

源码重新冻结于 `{manifest.get('captured')}`，指纹见 [manifest.json](manifest.json)。本轮与前次快照的文件系统实现有变化，因此前次 129 个门槛的历史结果与本轮结果分开记录，不将它们相加冒充同一版本的全量结论。

| 门槛 | 通过 | 失败／状态 |
|---|---:|---:|
{chr(10).join(table)}

## 新发现：跨内核启动后出现负耗时

两种 IPC、正常关机和突然掉电四种组合的数据恢复、图像独立参考、fsck、Attempt 编号隔离均通过；**四种组合的时间字段检查均失败**。`CLOCK_MONOTONIC` 随内核启动重新计时，旧时间戳仍保留在作业元数据里，恢复代码用新启动的 `now_ms()` 结束旧 Attempt、完成旧 Job，造成负区间。该问题影响作业／Attempt 耗时、时间线与跨启动性能统计，当前观察到的图像数据保持正确。

'''
drift=load(ART/'workspace-drift-review.json')
if drift and drift['changed_files']:
    note='\n**版本边界**：收尾时主工作区又更新了 `include/fs.h`、`src/fs/fs.cpp`、`src/server/server.cpp`，新增 I/O 失败后的文件系统健康检查及 `needs_remount` 观测。新旧 `recover()`、`finish()` 和时钟代码逐段哈希一致，时间问题没有在这些改动中修复。本轮一小时与掉电结果仅归属于上述冻结快照，后续工作区版本没有再完整重跑；差异和当时文件副本见[版本差异审查](artifacts/workspace-drift-review.json)。\n\n'
    text=text.replace('## 新发现：跨内核启动后出现负耗时',note+'## 新发现：跨内核启动后出现负耗时',1)
for e in examples:
    text+=f"- `{e['case']}`：Job {e['job']} 提交 `{e['submitted']}ms`，完成 `{e['completed']}ms`，相减为 **{e['completed']-e['submitted']}ms**；还有 {len(e.get('negative_attempt_intervals',[]))} 条负 Attempt 区间。\n"
text+='''
原始反例见 [reboots-results.json](artifacts/reboots-results.json)；每例保留重启前状态、新旧 boot_id、内核版本、uptime、命令和完整恢复状态。代码定位：[单调时钟](snapshot/src/common.cpp)、[恢复与完成逻辑](snapshot/src/server/server.cpp)。

建议后续把持久化时间与调度时钟分开：记录 boot_id 和绝对时间，同一启动内用单调时钟计算耗时；跨启动中断的 Attempt 使用明确的中断状态或不可比较标记，避免直接相减。修复后重跑本轮四个时间门槛。

## 掉电模型与证据

'''
text+=f"本轮使用独立 QEMU/KVM 和 Linux `{env.get('kernels',[{}])[0].get('version')}` → `{env.get('kernels',[{},{}])[1].get('version')}` 客体，启动时核对 boot_id、uptime 和程序 SHA-256。客体使用 ext4 容器文件系统，内层仍是项目自己的 inode 文件系统。每次突然掉电冻结并强杀独立 QEMU，丢弃全部客体 RAM；实验 NBD 设备按 FLUSH/FUA 持久化约定保留稳定 backing，并丢弃或部分保留尚未同步的 512B 扇区。\n\n"
text+='''两个设备对照首先证明：8 个未同步扇区（4KiB）在掉电后丢失，已同步的写在新内核里保留。自然写回的 48 例主要覆盖客体页缓存丢失；再补充 48 例 `sync_file_range` 写回调度，让未 FLUSH 的数据实际到达设备缓存，避免“部分保留策略一直没有脏数据可处理”。这项调度属于允许的操作系统写回，没有增加应用层 fsync。

'''
text+=f"强制写回矩阵共观察到 **{pending}** 个待同步扇区，在断电时丢弃 **{lost}** 个、按确定性策略保留 **{partial}** 个。两轮矩阵覆盖原子批量写入的缓存关闭／开启，以及 `free=0` 删除，在数据写回前后、日志记录同步、提交头同步、应用部分 home 页、应用完成和日志清除等 8 个窗口切断。每例恢复后验证完整旧／新态、保留文件、块与 inode 计数、fsck。\n\n"
text+='''来源与语义依据：[QEMU 启动方式](https://www.qemu.org/docs/master/system/linuxboot.html)、[NBD FLUSH/FUA 协议](https://github.com/NetworkBlockDevice/nbd/blob/master/doc/proto.md)、[sync_file_range 的写回与非持久化边界](https://man7.org/linux/man-pages/man2/sync_file_range.2.html)。本模型假设 512B 扇区原子，只执行明确列出的缓存保留策略；不声称覆盖物理介质内部撕裂、真实控制器掉电保护、宿主 Windows/NTFS 掉电或所有可能的写入排列。

原始结果：[设备对照](artifacts/controls-results.json)、[自然写回](artifacts/filesystem-results.json)、[强制写回](artifacts/filesystem_writeback-results.json)。每例目录中包含设备层请求顺序、切断前待同步量、保留／丢弃量、客体串口日志、两次启动信息和恢复状态。

## 持续运行

采用两个独立 Server，各保持同一个 PID，不用重启进程掩盖资源积累。每个 Server 为 4 个 Worker、128MiB 镜像、16 块缓存、100ms 图块演示延时、1800ms 看门狗，开启推测执行；调度为静态优先级。每轮四个并发客户端、三个账号，轮换 12 组固定输入、三种算子，所有下载结果与独立 Python 参考逐字节／SHA-256 比较，并检查每块唯一 COMMITTED。约每分钟交替注入忙碌 Worker SIGKILL、SIGSTOP／看门狗恢复；每八轮在空闲状态备份恢复，控制有限磁盘中的历史数据量。该工作负载验证持续服务与周期性恢复，不等同于无限保留历史作业。

'''
for ipc in ('socket','shm'):
    done=next((s for s in soaks if s['ipc']==ipc),None)
    if done:
        text+=f"- **{ipc}**：真实运行 **{done['elapsed_seconds']:.2f}s**，同一 Server PID `{done['same_server_pid']}`；{done['jobs_verified']} 个作业逐个正确，{done['rounds']} 轮负载，{done['backup_restores']} 次备份恢复，{done['confirmed_faults']} 次确认恢复的故障；fd 初末 `{done['initial_resources']['fd_count']} → {done['final_resources']['fd_count']}`，Server RSS 峰值 {done['rss_peak_kib']}KiB。\n"
    else:
        p=load(ART/(ipc+'-soak-progress.json'),{});text+=f"- **{ipc}**：仍在运行，最近采样 {p.get('elapsed_seconds',0):.1f}s，已验证 {p.get('completed_jobs',0)} 个作业；尚不写成一小时通过。\n"
text+='''
完整逐作业记录、状态压缩流、固定输入／独立参考、故障因果链、Server RSS/fd 曲线和内核子进程核对位于 `snapshot/evidence/stagesupplement-soak-*`。额外的 Worker RSS/fd/memfd 旁路采样从主长测中段开始，明确保留其实际观察时长，不冒充完整一小时 Worker 采样。

## 复现与收尾

入口代码位于 [harness](harness/soak.py)：`prepare_vm.py`（依赖仅下载解压到私有目录）、`build_guest.py`、`nbd_cache.py`、`power_hook.c`、`guest_agent.py`、`vm_tests.py`、`soak.py`、`observe_resources.py`。软件版本、官方来源、哈希、虚拟机命令和 guest 镜像版本见 [环境清单](artifacts/vm-environment.json) 与 [镜像历史](artifacts/vm-build-history.json)。

初次环境对照发现精简客体未启用回环接口、较旧内核缺少自动加载 CRC32C 模块的入口；两处只修正了测试环境，并重新执行有效对照。原控制轮结果保留，不列为项目缺陷。

'''
cleanup=load(ART/'supplement-cleanup.json')
if cleanup:
    text+=f"收尾审计已完成：{cleanup['registered_owned_directories']} 个登记目录均已不存在，无活动依赖；累计释放 {cleanup['tmpfs_memory_bytes_released']/1048576:.2f}MiB tmpfs 内存缓存、{cleanup['disk_bytes_released']/1048576:.2f}MiB 磁盘工作缓存。逐目录证明见 [清理记录](artifacts/supplement-cleanup.json)。正式输入、参考、逐作业记录、设备顺序、代码、软件版本与失败现场保留。\n\n"
    text+='原 VM 缓存删除后，已从持久化归档重新解包，实际启动 Linux 6.12 客体并完成 shm 反色作业，独立参考和 fsck 再次通过；验证缓存也已释放。[归档恢复验证](artifacts/runtime-restore-results.json)。\n'
else:text+='持续负载仍有依赖，临时目录暂留；清理触发条件是两个长测完成、所有 VM 结束并已持久化正式证据和复现环境。尚未宣称本轮缓存已清理。\n'
text+=f"\n记录更新时间：{datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()}。\n"
(ROOT/'SUPPLEMENT_ACCEPTANCE_2026-12-08.md').write_text(text,encoding='utf-8')
main=BUNDLE/'STRICT_ACCEPTANCE_2026-12-08.md';backup=BUNDLE/'STRICT_ACCEPTANCE_2026-12-08.before-supplement.md'
if not backup.exists():backup.write_bytes(main.read_bytes())
header=f"\n> **补充验收（{st}）：{verdict}。** 已新增虚拟机掉电、跨内核重启与一小时持续负载检查；详情见[补充验收记录](supplement_20261208/SUPPLEMENT_ACCEPTANCE_2026-12-08.md)。下方 129 项是前一轮既定范围的历史结果。\n\n"
original=backup.read_text(encoding='utf-8');title,body=original.split('\n',1);main.write_text(title+'\n'+header+body,encoding='utf-8')
save={'updated_at':datetime.datetime.now().astimezone().isoformat(),'reason':'user requested power-loss/reboot/soak addendum','original_report_sha256':sha(backup),'updated_report_sha256':sha(main),'original_copy_inventory':'COPY_VERIFICATION.json','supplement':str(ROOT),'verdict':verdict,'status':st}
(BUNDLE/'SUPPLEMENT_UPDATE.json').write_text(json.dumps(save,ensure_ascii=False,indent=2));print(json.dumps(save,ensure_ascii=False),flush=True)
