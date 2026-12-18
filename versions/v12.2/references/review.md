## 三分钟复核

交付目录下双击 _vault/review.html。浏览器启用本地脚本即可离线查看。按题看论断和引文，点击来源路径可查同一摘要被哪些问题引用或排除。按“待核实”聚焦未决问题，“含算式”可查操作数及列名。切换到“核查记录”可看缺口、跳过与检索范围。网页展示交付时的记录，不会联网或自行读取新输入。可打印所有问题。网页包含引用原文与路径，和交付文件遵守相同权限。

在用 v.write 生成约定的 index.json、operations.jsonl 或 ops.jsonl 时，finish 会把能辨认的版本、摘要、副本、别名、操作和恢复记录交叉核对。提醒只用于人工复核，工单使用其他字段或要求子集时仍以工单为准。

在输出目录运行以下命令。只执行来自可信交付的脚本。

```sh
python3 _vault/verify.py --input ../input
```

- 先读 result.json 的完成状态，再看 _vault/qa_report.md。对每条结论，按 citations.csv 的题号、论断序号（从 0 起）、来源路径、版本和行号对回原文。citations.json 另有登记表、原始 JSON 位置、ZIP 序号、编码和复查提醒。
- inventory.csv 记录类型、目录、权限、副本、摘要、登记与版本。审阅异常时查 searches.jsonl、audit.json、HANDOFF.md 和 manifest.json。原运行脚本在适用时留作 run.py，复跑需要同版工具和原输入，并在新目录重新设置权限范围。
- verify.py 用 checksums.json 核对主结果与证据包，用清单核对原有输入、依据和交付物，按记录的编码和成员序号回查引文。返回 0 表示这些一致性检查通过。脚本不证明答案语义正确，不检测后来新增的输入文件。校验和没有外部签名，无法抵御数据与校验清单被一起重写。数据更新后应重新盘点。

## 维护

在作品目录分别运行 tests/ 下的 Python 测试文件，以及 `python3 benchmark/run_benchmark.py` 和 `python3 benchmark/trace_check.py`。复用题集及评分方法见 benchmark/RUBRIC.md。vault.py 是 archive-vault 12.0 共用引擎，KB 接口在 kb.py，表格取数与复算在 calctrace.py，预览和离线查证分别由 briefing.py、reader.py 实现。另有 formats.py、changes.py 和 impact.py，八个模块同目录存放。许可证见 LICENSE.txt。


