---
name: evidence-vault
description: 科研知识库问答，跨文件检索、版本比对、统计复算、证据回链与缺证判定。
---

先确认权限，离线只读。已看 task.md 和 case.json 就仅预览材料。都未读加 --job，只缺一份加 --case 或 --task。禁读项加 --skip 路径。
```sh
python3 -B /skills/weekly-skill/desk.py
```

接着直接写 /app/work/run.py 并运行。按下列接口，无需查签名或源码。先在脚本内按题检查口径和必引位置。v.done() 已输出核验与答案摘要，勿重复打印题面、结果和引文。
```python
import sys
sys.path.insert(0,"/skills/weekly-skill")
from desk import Desk
v=Desk("台账路径") # id,sha256，自动核对含ZIP的原件，无表用 Desk()
# v.case 原工单；v.read(ref) 原文行列表
# v.scan(ref,sheet=None,header=None) → (原行号,字符串字典) 迭代器
# v.n(ref,rows=None,by=None,sheet=None) 计行，by=键列列表 计组合数，first=True 取首行号
# x=v.m(ref,field,op="mean",rows=None,where=None,by=None,missing=(),sheet=None)
# v.add(qid,value,text,*sources,status="answered",missing=None,places=None)
# v.add("题号",x*100,"口径",("方法路径",2),places=5)
# v.add("题号",None,"依据",("编号",1,5),status="insufficient",missing="缺口")
v.done()
```

ref 用编号或路径，来源元组可多组，自动补摘要、原文和登记号。冲突用 conflict。数值尽量用 n/m/match 对象做四则并直接传给 add，才能重读原件复算。计数用 v.n(ref,sorted(行号))，单值用 v.m(ref,列,"value",rows=[行号])，不要把 len 或 .value 交给 add。m 另支持 sum/sumsq/mean/sd/min/max/median/count/unique。x.value 是 Decimal，places 末步舍入。检索用 v.search(*词)，先据勘误核对版本，历史引用显式标注。其他契约按需查 REFERENCE.md 并补全 v.result。
