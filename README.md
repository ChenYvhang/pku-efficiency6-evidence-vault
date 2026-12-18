# 证据手册 14

**北大专场第六期学术效率赛　赛题 2「科研知识库问答」**

作品名称为 **证据手册 14**（evidence-vault），参评版本为 **V14.0**，**Attempt ID 为 168492**。[比赛题面](https://play.bohrium.com/challenge/challenge-80dd5ddc/guide)　[参评 Skill](evidence-vault/)　[完整作品说明](evidence-vault/SUBMISSION.md)

## 评审查阅顺序

| 想核对的内容 | 材料与操作 |
|---|---|
| 同一编号为何对应两条记录 | 下载 [交互演示](review/demo.html)，用浏览器打开。查看 2007–2008 年的 N2A1，将每组门槛从 16 改到 17。 |
| 原件和完整任务 | [数据出处与加工](review/SOURCES.md)、[原件摘要](review/inputs.json)、[工单生成器](review/cases.py)。按[复核说明](review/README.md)生成题面和参考值。 |
| 真实执行用了多少次调用 | [测试方案](review/protocol.md)和[逐次结果](review/scores.csv)列出两张工单、两种条件、每种两次独立执行。 |
| 答案和引文怎样判定 | [独立 SQL 复算](review/check_inputs.py)检查参考值和位置，[评分脚本](review/grade.py)检查交付文件。 |
| 接手者如何对照原始产物 | 飞书评审文档所附 `evidence-v14-review.zip` 中，`runs/field/base1` 和 `runs/field/v14a` 分别保存普通组与 V14 同题输出、执行脚本和命令记录。 |

本页登记参评版本并索引实测材料。对应的 [原始 V14 文件](https://github.com/ChenYvhang/pku-efficiency6-evidence-vault/tree/7f22989607e7f315ad820a2e22b892010892c0a8/evidence-vault) 保持不变。以上数字及下文对照均来自本地复核，平台成绩以官方发布为准。

## 作品简介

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
