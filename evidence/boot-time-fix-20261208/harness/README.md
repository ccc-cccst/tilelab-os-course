# 本轮复现入口

生产版本及限制见 `../../../docs/TIMING_FIX_ACCEPTANCE_2026-12-08.md`，统一验收入口为
`../../../docs/ACCEPTANCE.md`。当前结果审计入口是 `audit_current.py`，读取各阶段结果行并
验证原始输出、时间域、指纹和清理。终端退出码不能替代其中的逐项判定。

1. `restore_vm_environment.py`：从已验 SHA 的专属归档恢复运行时。
2. `vm_tests.py controls/filesystem/filesystem_writeback/reboots/same_kernel`：分别执行一个阶段；需 KVM 权限。
3. `archive_and_clean_vm.py`：全部阶段（含计时）通过后，归档并清理当前登记的唯一 VM 缓存。
4. `check_runtime_restore.py`：再从归档实际启动并校验图像，完成后清理验证缓存。
5. `soak.py socket 3600`、`soak.py shm 3600`：在冻结源码目录中各累计运行一小时。
6. `audit_current.py`：所有本轮原始记录完成后进行最终核对；`--partial` 只输出阶段结果。

`final_audit.py`、`write_report.py`、`unit_regression.py`、`capture_workspace_drift.py` 和
`prepare_vm.py` 是从旧补测包复制的历史工具，本轮未执行，不属于本轮最终复核入口。
原目录和原轮次的 FAIL 均保留。重新实验应创建新的目录与冻结版本，不覆盖本轮证据。
