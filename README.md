# 证据手册 14

面向科研档案的可复核问答 Skill。保留原件、版本依据、逐题引用和复算记录。没有授权、文字不可读或证据不足时，分别记录原因。适用于能够执行本地 Python 的 Agent。

**本次参赛作品完整目录为 [evidence-vault](evidence-vault/)**。安装时只取这个子目录。根目录中旧版文件保留以方便追溯，[此前发布版本](https://github.com/ChenYvhang/pku-efficiency6-evidence-vault/tree/5c2ad90555c7139b7f40a2872e314976fcd86b0c)可按提交记录查看。

[使用与效果](evidence-vault/SUBMISSION.md)　[Skill 入口](evidence-vault/SKILL.md)　[复现两张公开工单](review/README.md)　[下载离线交互演示](review/demo.html)

## 一次科研复核

Palmer 企鹅数据的第 4 行和第 188 行都有编号 N2A1。两条记录属于不同调查。把编号当成跨季唯一键，会在 2007 至 2008 年的 224 条记录中少算 78 条。在 [原始与整理表](https://allisonhorst.github.io/palmerpenguins/) 中核对年份和体重，再用复合键计算。离线演示还可以调整每组最低样本量，观察哪些组退出以及均值如何变化。将 review/demo.html 下载后用浏览器打开即可。

## 离线自检

```sh
cd evidence-vault
python3 -B benchmark/run_benchmark.py
python3 -B tests/records_test.py
python3 -B tests/replicate_test.py
```

平台安装至 /skills/weekly-skill。输入只读，默认 /input，工作目录 /app/work，交付目录 /app/output。常规功能仅依赖标准库，提取 PDF 文字需 pdftotext 或 pypdf。示例基准完全在临时目录执行。

## 本地验证范围

每组独立执行两张真实数据工单各两次。首次联合通过率均为 48/48，V14 全程输出减少 32.4%，沙箱调用减少 24%。在四份 V14 首次交付上逐项修改答案并更新文件摘要，原始数据复算识别出 44/44 次修改。该实验只检查给定改动，不代表评测平台成绩。[逐次结果](review/scores.csv)和[适用边界](review/protocol.md)可供复查。

工具采用 [MIT](evidence-vault/LICENSE.txt) 许可，研究档案的来源及许可另见 [SOURCES](review/SOURCES.md)。
