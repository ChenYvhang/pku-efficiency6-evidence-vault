---
name: evidence-vault
description: 科研资料库问答、版本与证据回链、统计复算、索引和断链恢复。Research library QA. 先运行 kb.py init，已读工单时加 --materials。
---

```sh
python3 /skills/weekly-skill/kb.py init
```

**只读一次工单。** 上面已含 task.md、case.json 和带行号的选行。已读两份则用 `init --materials`。额外禁读项首次加 --skip 路径，不列内部文件名。只读输入，不联网。预览折叠副本、缩短摘要，引用原行，统计用整表。

直接写一份 /app/work/run.py 并运行 `python3 -B /app/work/run.py`。从 v.case、表格和依据取值，换批次也能重跑。首次写齐交付，无需打印数据、看源码或另写预演脚本。

```python
import sys
sys.path.insert(0,"/skills/weekly-skill")
from kb import KB, digest, resolve
v=KB()
case,R=v.case,v.draft()
# rows=v.table(p)  # 行字典，先合入勘误
# C=v.catalog(rows,状态字典,id_key="id",hash_key="sha256",aliases=别名对子列表)
# p=C.paths[编号][0]  # 先查是否缺件
# refs=v.refs(登记号或路径,2,5)  # 历史版加 historical=True
# a=v.answer(题号,值,v.claim("论断",refs),rejected=[v.reject(p,"原文","理由")])
# 按契约填 R 及 v.write(相对路径,对象) 附件
v.finish(R)  # 要索引和三列日志可改 v.finish(R,index=C.index,log="ops.jsonl")
```

- 按完整摘要认定，按生效日与撤销关系选版。每条论断配依据，版本另引通知。C.index 含 id、sha256、version_status、paths、aliases。另有 C.evidence、C.resolved、C.issues。v.cite(p,line=2) 或 v.cite(p,"片段")。文本物理行、Word 非空段从 1 起。ZIP 用 包.zip!/成员。
- v.answer(id,value,*claims,status="answered",rejected=[],missing=None)。冲突列双方。缺证先 v.search("词",any=True)，填 None，说明范围与缺口。v.lines(p) 自动解码。排除用 v.reject(p,reason="原因",line=n)。跨批次用 v.header(p) 取表头引文列表，勿固定行号。
- x=v.cell(p,条件字典,列) 取唯一行。g=v.group(p,条件字典,列,"max",key=编号列) 筛全表，另支持 min/sum/mean，wmean 加 weight=正权重列。可加 window=(时间列,含起点,不含终点)，时间均带时区。x.raw 与 g.raw 为字符串。g.count、g.winners、g.weight_sum 分别为计数、并列项、权重和，.citations 含表头与原行。
- z=v.calc("g",g=g,places=2,unit="单位")，也可四则运算，变量用 group、cell 或 v.number(引文,"数字")。同题填 z.value 和原样 z.claim，另引筛选和换算规则。
- row=v.recover(完整摘要,目标)，失败返回 None。可引用时 v.allow(row["src"],断链号)。日志写 src、dst、sha256。finish 会自动运行独立复核，通过后按摘要交代结果，不用重读文件。详见 _vault/review.html。
