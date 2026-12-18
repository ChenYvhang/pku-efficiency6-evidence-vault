---
name: evidence-vault
description: 科研资料库问答、版本比对、统计复算和引文回查。
---

先确认权限，离线只读。已看 task.md 和 case.json 就仅预览材料。都未读加 --job，只缺一份加 --case 或 --task。禁读项加 --skip 路径。
```sh
python3 -B /skills/weekly-skill/desk.py
```

接着直接写 /app/work/run.py 并运行。按下列接口，无需查签名或源码。全表计算，断言结果和必引位置。v.done() 已输出核验与答案摘要，勿重复打印题面、结果和引文。
```python
import sys
sys.path.insert(0,"/skills/weekly-skill")
from desk import Desk
v=Desk("台账路径") # id,sha256，自动核对含ZIP的原件，无表用 Desk()
# v.case 原工单；v.read(ref) 原文行列表
# v.scan(ref,sheet=None,header=None) → (原行号,字符串字典) 迭代器
# x=v.m(ref,field,op="mean",rows=None,where=None,by=None,missing=(),sheet=None)
# v.add(qid,value,text,*sources,status="answered",missing=None,places=None)
# v.add("题号",x*100,"口径",("方法路径",2),places=5)
# v.add("题号",None,"依据",("编号",1,5),status="insufficient",missing="缺口")
v.done()
```

ref 用编号或路径。来源可传多组元组，自动带摘要、原文和登记号。冲突用 conflict。m 支持 count/unique/mean/sum/sumsq(平方和)/min/max/median/sd/value 和四则。将对象直接传给 add 以绑定复算、表头、首末及极值。x.value 为 Decimal，places 末步四舍五入。
