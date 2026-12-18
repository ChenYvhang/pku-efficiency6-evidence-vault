---
name: evidence-vault
description: 科研资料库问答、版本冲突、统计复算和带摘要的原文引证。先运行 desk.py。
---

按两步交付。离线、只读输入。第 1 步只运行下行，已含工单、case.json、材料行号和样例。已读两份则加 --materials，额外禁读项加 --skip 路径。
```sh
python3 -B /skills/weekly-skill/desk.py
```

第 2 步直接写 /app/work/run.py 并运行 python3 -B /app/work/run.py。计算及核对断言放入脚本。用以下完整接口即可，无需试探、查看源码或重读报告。
```python
import sys
sys.path.insert(0,"/skills/weekly-skill")
from desk import Desk
v=Desk("台账相对路径") # 有效的 id,sha256 表，默认 current。无台账用 Desk()
# ls=v.read("编号或路径")  # 全文字符串列表，ls[0] 为第1行
# for n,r in v.scan("编号或路径"): ... # CSV/TSV 全表，n=首物理行号，r=字符串字典
# v.add("题号",值,"解释或代入式",("编号或路径",1,5),("另一来源",3)) # 任意个来源，整行自动补摘要
# v.add("题号",None,"依据",("编号",2),status="conflict",missing="缺口") # 或 insufficient
v.done() # 自动填总状态、核对摘要及引文、独立复核，勿再改文件
```

v.add 可加 places=位数，十进制末步四舍五入并补零，返回答案字典。原始数字序列可直接用 z=v.stat(编号,升序物理行号列表,"sd",places=8) 作值，支持 mean、sd(n−1)、lag1(全样本中心及平方和)、median、min、max、sum、count。分隔表另加 field=列名。自动引首尾，按工单补其余依据。

v.case 是原字典，v.result 可补契约字段。复杂选版、Excel、断链恢复另见 ADVANCED.md。