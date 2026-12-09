# 公开摘要与完整实验资料

仓库公开源码、测试、图表、满盘回归输入和当前文档直接引用的小型 JSON 摘要。
运行 `python3 -B tests/public_evidence.py` 可核对这些公开摘要是否完整、文本 SHA 是否一致；
它不会把摘要等同于重新执行实验。

完整原始资料保存在本地 `evidence/`，包括冻结源码、逐作业输出、压缩长测状态、
虚拟机设备轨迹和已验证的 QEMU／内核运行时。它们按 `.gitignore` 排除，当前没有
宣称 GitHub 仓库已包含完整实验归档。文档中的目录级原始记录须在该本地完整副本查看。

`tests/acceptance_receipt.py` 是完整本地证据验证器，需要其清单中的全部正式附件。
从 GitHub 克隆后，先执行 `make test timing-test improvement-test` 重新验证当前源码；
使用公开摘要验证器浏览已保存结论。完整存储与 sanitizer 检查分别为
`make strict-storage-test` 和 `make sanitizer-test`。

每个历史结论只适用于该轮源码指纹。2026-12-08 的 96 个 VM 掉电窗口和一小时长测
是历史冻结版本证据，后续组提交、删除及格式扩展的检查以新验收记录为准。
