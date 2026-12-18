---
name: evidence-vault
description: 科研资料问答、原始引文和可复算统计。先运行 desk.py。
---

### 用一次预览和一次脚本交付

输入只读、离线。先只运行下行，已含工单、case 和带行号的样例。读过工单及 case 才加 --materials。额外禁读项加 --skip 路径。
```sh
python3 -B /skills/weekly-skill/desk.py
```

下一次调用直接写 /app/work/run.py 并运行 python3 -B /app/work/run.py。常规作答使用下列公开接口。把动态取数、断言、核对放在脚本内。为控制终端用量，不要整本打印代码、手册、工作表或报告。接口不确定用 desk.py --api，只有定位具体异常才查相关实现。

```python
import sys
sys.path.insert(0,"/skills/weekly-skill")
from desk import Desk
v=Desk("台账路径")  # 自动按 id,sha256 登记和核对 ZIP，无台账用 Desk()
# for n,r in v.scan("编号"): ...  # n 是首物理行号，r 是字符串字典
# x=v.m("编号","值列","sum",rows=入选行号列表)
# v.add("题号",x/100,"解释",("方法路径",2),places=6)
# v.add("题号",None,"依据",("编号",1,5),status="insufficient",missing="缺口")
v.done() # 自动填状态并独立复核，直接按摘要交付
```

v.case 是原字典。v.read(编号或路径) 返回全行列表。v.add 可接多个 (编号或路径,行号,...)，整行自动补 path,line,quote,sha256,doc_id。冲突用 conflict。表格值优先传 v.m 对象，自动附表头和入选首末。支持对象间及与常数的四则，places 末步四舍五入，f"{x:.6f}" 可显示，勿把 .value 代替对象传入。

v.m(编号,列名,方法) 支持 count/unique/mean/sum/min/max/value/median/sd(n−1)。rows 用升序、不重复的物理行号。distinct=True 按所有字段去重，where={"列":"值"} 等值筛选。逗号、分号和 TSV 自动识别。分组与时序见 ADVANCED.md。