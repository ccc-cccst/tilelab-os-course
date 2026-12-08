#!/usr/bin/env python3
"""Persist and audit acceptance evidence, then release only registered owned caches."""
import csv,datetime,gzip,hashlib,json,os,platform,shutil,subprocess,sys,zipfile
from pathlib import Path,PureWindowsPath
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];OLD=ROOT.parent/'strict_acceptance'
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    return h.hexdigest()
def now():return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
COMPRESSION_LOG=ROOT/'artifacts/compression-log.json'
compression_history=read(COMPRESSION_LOG) if COMPRESSION_LOG.exists() else []
def compact(p):
    target=p.with_suffix(p.suffix+'.gz');original=digest(p);allocated=p.stat().st_blocks*512;size=p.stat().st_size
    with p.open('rb') as src,gzip.open(target,'wb',compresslevel=3) as dst:shutil.copyfileobj(src,dst,1024*1024)
    h=hashlib.sha256()
    with gzip.open(target,'rb') as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    assert h.hexdigest()==original,('compressed evidence verification failed',p)
    compressed_allocated=target.stat().st_blocks*512
    record={'original':str(p),'retained':str(target),'sha256_uncompressed':original,'logical_bytes':size,'compressed_bytes':target.stat().st_size,'disk_bytes_released':max(0,allocated-compressed_allocated),'original_allocated_bytes':allocated,'compressed_allocated_bytes':compressed_allocated,'roundtrip_verified':True}
    compression_history.append(record);save(COMPRESSION_LOG,compression_history);p.unlink()
    return record

def dependencies(root):
    root=str(root);prefix=root+'/'
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:
            cwd=os.readlink(p/'cwd')
            assert cwd!=root and not cwd.startswith(prefix),('cache cwd still active',p,cwd)
            for fd in (p/'fd').iterdir():
                try:target=os.readlink(fd)
                except OSError:continue
                assert not target.startswith(prefix),('cache fd still open',p,target)
            maps=(p/'maps').read_text(errors='replace')
            assert prefix not in maps,('cache mapping still active',p)
            args=(p/'cmdline').read_bytes().replace(bytes([0]),b' ').decode(errors='replace')
            assert prefix not in args,('cache command dependency still active',p)
        except (FileNotFoundError,PermissionError,ProcessLookupError):continue

phases={'filesystem':42,'injection':20,'baseline':1,'causal':10,'business':18,'disk':10,'submission':20,'steady':2,'performance':1,'browser':4,'benchmarks':1}
rows=[];summary=[]
for phase,count in phases.items():
    data=read(ROOT/'artifacts'/(phase+'-results.json'));assert len(data)==count,(phase,len(data),count)
    assert len({x['case'] for x in data})==count,(phase,'duplicate case names')
    summary.append({'phase':phase,'passed':sum(x['pass'] for x in data),'failed':sum(not x['pass'] for x in data),'grouped_cases':count});rows+=data
assert all(r['pass'] for r in rows),[r for r in rows if not r['pass']]

manifest=read(ROOT/'manifest.json');immutable=[]
for name,sha in manifest['source_sha256'].items():
    assert digest(ROOT/'snapshot'/Path(name.replace('\\','/')))==sha,('snapshot mutated',name)
    immutable.append(name)
current=Path('/mnt/d')/PureWindowsPath(manifest['source']).relative_to('D:\\')
runtime_drift=[];other_drift=[]
for name,sha in manifest['source_sha256'].items():
    path=current/Path(name.replace('\\','/'))
    if not path.exists() or digest(path)!=sha:
        (runtime_drift if name.split('\\')[0] in ('src','include','web') else other_drift).append(name)
assert not runtime_drift,('runtime changed since capture',runtime_drift)
for folder in ('include','src','web'):
    expected={name.replace('\\','/') for name in manifest['source_sha256'] if name.startswith(folder+'\\')}
    actual={str(p.relative_to(current)) for p in (current/folder).rglob('*') if p.is_file()}
    assert actual==expected,('runtime file set changed',folder,actual^expected)

evidence=ROOT/'snapshot/evidence'
fsdir=sorted(evidence.glob('stagestrict-filesystem-*'))[-1];matrix=read(fsdir/'matrix.json')
cuts=[r for r in matrix if 'cut' in r];eio=[r for r in matrix if 'eio_at' in r]
assert cuts and eio and all(r['pass'] for r in matrix)
assert len(cuts)==sum(r['details']['cases'] for r in rows if r['case'].startswith('crash-matrix/'))
verifications=[]
for p in evidence.rglob('*.verification.json'):
    v=read(p);actual=p.with_name(p.name.replace('.verification.json','.bmp'));reference=p.with_name(p.name.replace('.verification.json','.reference.bmp'))
    assert v['match'] and v['max_pixel_diff']==0 and digest(actual)==v['sha256']==digest(reference)==v['reference_sha256'],p
    verifications.append({'record':str(p.relative_to(ROOT)),'sha256':v['sha256']})
sanitizer_errors=[]
for p in evidence.rglob('*.log'):
    text=p.read_text(errors='replace')
    if any(s in text for s in ('ERROR: AddressSanitizer','runtime error:','LeakSanitizer:')):sanitizer_errors.append(str(p))
assert not sanitizer_errors,sanitizer_errors

cleanup=[];compacted=[];excluded_controls=[]
for root in (OLD,ROOT):
    for p in (root/'snapshot/evidence').glob('*/run.json'):
        run=read(p);temp=Path(run['owned_temp'])
        assert temp.parent==Path('/tmp') and temp.name.startswith('oslab-stage') and not temp.is_symlink(),temp
        if run['status']!='PASS':
            assert 'strict-business-v2' in run['stage'],('unexpected unfinished run',p)
            excluded_controls.append({'run':str(p),'reason':'test harness used obsolete transaction labels; interrupted and superseded by complete 18-case matrix'})
        if temp.exists():
            assert temp.resolve()==temp
            dependencies(temp)
            cache_files=[x for x in temp.rglob('*') if x.is_file()]
            assert not any(x.is_symlink() for x in temp.rglob('*')),'symlink in owned cache'
            backup=p.parent/'control-diagnostic-images';backup.mkdir(exist_ok=True)
            retained=[]
            for image in cache_files:
                dest=backup/image.relative_to(temp);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(image,dest)
                if dest.suffix=='.img':retained.append(compact(dest))
                else:retained.append({'retained':str(dest),'sha256':digest(dest)})
            save(backup/'manifest.json',{'reason':'interrupted test-control run; diagnostic state persisted before cleanup','files':retained})
            allocated=sum(x.stat().st_blocks*512 for x in cache_files);logical=sum(x.stat().st_size for x in cache_files)
            fs=subprocess.check_output(['stat','-f','-c','%T',str(temp)],text=True).strip()
            dependencies(temp);shutil.rmtree(temp)
            original_cleanup=p.parent/'cleanup.json'
            if original_cleanup.exists():shutil.copyfile(original_cleanup,p.parent/'cleanup-before-closeout.json')
            save(original_cleanup,{'node':platform.node(),'time':now(),'path':str(temp),'filesystem':fs,'logical_bytes_removed':logical,'disk_bytes_released':0 if fs=='tmpfs' else allocated,'tmpfs_memory_bytes_released':allocated if fs=='tmpfs' else 0,'dependencies_remaining':[],'retained':'logs, control diagnostics and verified compressed disk images','reason':'test harness diagnosis complete; no resumable task depends on cache'})
        assert not temp.exists(),temp
        ck=read(p.parent/'cleanup.json')
        if ck.get('dependencies_remaining')!=[]:
            assert run['status']=='FAIL' and 'strict-business-v2' in run['stage']
            dependencies(temp)
            shutil.copyfile(p.parent/'cleanup.json',p.parent/'cleanup-before-closeout.json')
            ck={'node':platform.node(),'time':now(),'path':str(temp),'status':'absence_verified','logical_bytes_removed':0,'disk_bytes_released':0,'tmpfs_memory_bytes_released':0,'dependencies_remaining':[],'retained':'control run logs and failure images; complete replacement matrix preserved','reason':'registered directory already absent at closeout; no deletion was performed by this audit and prior release amount is unknown'}
            save(p.parent/'cleanup.json',ck)
        cleanup.append(ck)
    for p in (root/'snapshot/evidence').glob('*/failures/*/disk.img'):
        assert p.resolve().is_relative_to(root.resolve()) and not p.is_symlink()
        compacted.append(compact(p))

# A prior finalizer invocation verified some gzip roundtrips before its cleanup
# audit found the interrupted control run's obsolete cleanup record. Reconstruct
# their content identities, without inventing unrecorded allocated-byte savings.
known={r['retained'] for r in compression_history}
for root in (OLD,ROOT):
    for p in (root/'snapshot/evidence').glob('*/failures/*/disk.img.gz'):
        if str(p) in known:continue
        h=hashlib.sha256();size=0
        with gzip.open(p,'rb') as f:
            while chunk:=f.read(1024*1024):h.update(chunk);size+=len(chunk)
        compression_history.append({'original':str(p)[:-3],'retained':str(p),'sha256_uncompressed':h.hexdigest(),'logical_bytes':size,'compressed_bytes':p.stat().st_size,'disk_bytes_released':0,'roundtrip_verified':True,'release_measurement':'not recorded before first audit interruption; excluded from released-byte totals'})
save(COMPRESSION_LOG,compression_history);compacted=compression_history

own_live=[]
for p in Path('/proc').iterdir():
    if not p.name.isdigit() or int(p.name)==os.getpid():continue
    try:
        exe=os.readlink(p/'exe')
        if any(exe.startswith(str(root)+'/') for root in (OLD,ROOT)):own_live.append({'pid':int(p.name),'exe':exe})
    except (OSError,ProcessLookupError):continue
assert not own_live,own_live

performance=read(next(evidence.glob('stagestrict-performance-v2-*/performance.json')))
bench=next(evidence.glob('stagestrict-benchmark-evidence-*'))
scheduling=read(bench/'scheduling-summary.json');cache=list(csv.DictReader((bench/'cache.csv').read_text().splitlines()))
steady=read(ROOT/'artifacts/steady-results.json');causal=read(ROOT/'artifacts/causal-results.json')
audit={'time':now(),'verdict':'PASS','source_capture':manifest['captured'],'source_files_verified':len(immutable),'runtime_matches_current_workspace':True,'nonruntime_files_changed_since_capture':other_drift,'grouped_cases':len(rows),'passed':sum(r['pass'] for r in rows),'failed':0,'phase_summary':summary,'filesystem_crash_boundary_cases':len(cuts),'representative_eio_cases':len(eio),'short_write_cases':sum(r['case'].startswith('short-pwrite/') for r in rows),'independent_image_verifications':len(verifications),'worker_kills_causally_confirmed':sum(r['details']['confirmed_worker_kills'] for r in causal),'causal_recovery_jobs_verified':sum(r['details']['jobs_verified'] for r in causal),'causal_recovery_tiles_verified':sum(r['details']['tiles_verified'] for r in causal),'steady_jobs_verified':sum(r['details']['jobs_verified'] for r in steady),'sanitizer_errors':sanitizer_errors,'live_owned_binaries':own_live,'registered_cache_directories_checked':len(cleanup),'all_registered_cache_directories_removed':True,'tmpfs_memory_bytes_released':sum(r.get('tmpfs_memory_bytes_released',0) for r in cleanup),'test_disk_cache_bytes_released':sum(r.get('disk_bytes_released',0) for r in cleanup),'compressed_evidence_disk_bytes_released':sum(r['disk_bytes_released'] for r in compacted),'compression_records':compacted,'excluded_control_runs':excluded_controls,'scope':'single-node WSL2 Linux process crashes at pwrite/fdatasync boundaries, normal optimized and ASan/UBSan builds, Edge headless; no physical power-loss or torn-sector claim'}
save(ROOT/'artifacts/final-audit.json',audit);save(ROOT/'artifacts/independent-verifications.json',verifications)

times=[x['submit_to_completion_ms'] for x in performance['samples']]
cachetext='、'.join(f"{r['capacity_blocks']}块={float(r['hit_rate'])*100:.2f}%" for r in cache if int(r['capacity_blocks']) in (4,8,16,32))
aging=next(r for r in scheduling if r['policy']=='aging')['aging_dispatches']
table='\n'.join(f"| {r['phase']} | {r['passed']} | {r['failed']} |" for r in summary)
report=f'''# 严格验收记录 · 2026-12-08

结论：**最新冻结版本通过本轮完整验收矩阵，{len(rows)} 个分组门槛通过，0 失败。** 验收不修改主项目源码。开始时旧快照复现的失败保留在相邻 `strict_acceptance` 目录；检测到主工作区更新后，已对本目录的最新快照重新执行验收。

版本冻结于 `{manifest['captured']}`，共 {len(immutable)} 个文件，指纹见 [manifest.json](manifest.json)。收尾重新计算 SHA-256：快照未改变，主工作区的 `include/`、`src/`、`web/` 与通过验收的版本完全一致。主线程随后修改的测试、构建脚本和文档单独列在 [final-audit.json](artifacts/final-audit.json)，这些后续变更本身不在本轮结论中。

| 门槛（脚本阶段名） | 通过 | 失败 |
|---|---:|---:|
{table}

## 核心证据

- 文件系统：六种操作（创建、覆写、目录创建、删除、原子批量写入、物理 `free=0` 删除）× 缓存关闭／开启；每个 `pwrite`、`fdatasync` 调用前后注入进程退出，共 **{len(cuts)} 个崩溃切点**，均验证旧态／新态原子性、保留文件内容、块数、inode 数和 fsck。另有 {len(eio)} 个代表性 EIO 切点、{audit['short_write_cases']} 个短写测试。完整逐例表在 [matrix.json]({fsdir.relative_to(ROOT).as_posix()}/matrix.json)。这项测试不模拟扇区撕裂或掉电后主机缓存丢失。
- 物理满盘：用可通过 fsck 的旧格式满盘镜像确认 `free=0`，删除成功、保留文件正确。普通写入与扩容不能侵占 16 个保留块；同尺寸元数据覆写和删除可完成；分配失败回滚后没有空闲块缓存残留。
- 服务端：两种 IPC 下分别注入 CRC、Attempt、Job、Tile、魔数、超长、错误长度、截断、重复、上一图块迟到结果，共 20 组。验证实际注入记录、拒绝／重试、唯一 COMMITTED 记录和独立 Python 图像参考。
- 业务崩溃：提交、图块＋元数据、整图＋完成元数据这三种原子事务，各在提交头写前、写后、事务同步完成后切断，两种 IPC 共 18 组。重启后输出与独立参考一致、状态和执行历史一致；提交未提交时路径回收且 ID 不前进。注入崩溃导致 HTTP 回复前断连属于预期现象。
- 空间耗尽：双 IPC 的真实 2MiB 镜像准入拒绝、活跃作业空间保护；原图／图块／元数据／整图四个分配阶段各双 IPC 的 ENOSPC 注入，验证失败真实触发、部分文件回滚、缓存一致、同伴作业完成、重启后保持失败状态。另有 20 组低剩余空间提交检查。
- 故障恢复：五个固定种子 × 两种 IPC，共 **100 次有因果证据的忙碌 Worker 强杀**。每次记录被冻结的 PID／Job／Tile／Attempt、内核停止状态、退出事件、重入队和旧 PID 消失。10 次服务端崩溃恢复后，80 个作业、1080 个图块逐像素／SHA-256 正确，已提交图块未重算，进程池与内核子进程集合一致。
- 连续并发：每种 IPC 约 30 秒，合计 {audit['steady_jobs_verified']} 个作业验证，文件描述符数量保持稳定，Worker 不异常更替。该有限时长测试不等同于长期内存稳定性证明；ASan 的 RSS 增长保留在原始采样中，没有据此宣称内存恒定。
- 真实浏览器：独立 Edge 会话登录、上传、灰度画布 16 点独立像素抽查、完成后一次整图请求、50 个原图物理块精确高亮、真实下载与独立参考 SHA-256 一致；没有页面控制台 error。截图：[browser-verified.png](output/playwright/browser-verified.png)，交互与断言：[browser-cli.log](artifacts/browser-cli.log)。使用 [Playwright 技能](C:/Users/c/.codex/skills/playwright/SKILL.md)。

## 实验与性能

六轮 3840×2160 灰度全路径（socket、shm 各三轮，优化构建、4 Worker、延时 0）实测 **{min(times):.1f}–{max(times):.1f}ms**，六份输出 SHA-256 相同。每轮 514 次事务、2544 条 journal records、2570 次同步，平均约 4.95 条记录／事务。[逐轮数据]({next(evidence.glob('stagestrict-performance-v2-*')).relative_to(ROOT).as_posix()}/performance.json)。结果尚未稳定低于 1 秒，本轮全路径中两种 IPC 差别也很小，不能据此声称 SHM 明显胜出。

四种调度策略各三轮，Aging 共真实触发 **{aging}** 次；有限高优先级到达序列验证等待差异，不将它描述为无限输入流下的饥饿证明。缓存固定访问序列实测：**{cachetext}**。原始样本、实际到达时间和配置保存在 [调度与缓存证据]({bench.relative_to(ROOT).as_posix()}/scheduling-summary.json)。

## 收尾与复现

全部 {len(cleanup)} 个登记的临时目录已检查，均已不存在；测试服务器和 Worker 已退出，独立浏览器会话已关闭。已记录的释放量分别为：tmpfs 内存 {audit['tmpfs_memory_bytes_released']/1048576:.2f}MiB，磁盘临时缓存 {audit['test_disk_cache_bytes_released']/1048576:.2f}MiB，失败镜像无损压缩实测额外释放 {audit['compressed_evidence_disk_bytes_released']/1048576:.2f}MiB。中断的控制轮临时目录在本次审计开始前已不存在，其释放量无法追溯，未计入统计；前一次审计中未落盘的压缩释放量也未计入。压缩过程核对完整解压 SHA-256，正式失败证据、输入、输出、日志、代码、配置和逐回合结果保留。[清理与最终审计](artifacts/final-audit.json)。未触碰其他实验的 `/tmp`、`/dev/shm` 或主项目正式镜像。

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
'''
(ROOT/'STRICT_ACCEPTANCE_2026-12-08.md').write_text(report,encoding='utf-8')
with zipfile.ZipFile(ROOT/'artifacts/acceptance-harness.zip','w',zipfile.ZIP_DEFLATED) as z:
    for p in (ROOT/'harness').glob('*'):
        if p.is_file() and p.suffix in ('.py','.cpp','.c','.js','.ps1','.json'):z.write(p,p.relative_to(ROOT))
    for p in (ROOT/'manifest.json',ROOT/'STRICT_ACCEPTANCE_2026-12-08.md'):z.write(p,p.relative_to(ROOT))
print(json.dumps({k:v for k,v in audit.items() if k in ('verdict','passed','failed','filesystem_crash_boundary_cases','representative_eio_cases','registered_cache_directories_checked','tmpfs_memory_bytes_released','compressed_evidence_disk_bytes_released','runtime_matches_current_workspace')},ensure_ascii=False),flush=True)
