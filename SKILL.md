---
name: evidence-vault
description: 在一批科研文件上回答问题并给出可复核的引用时使用：工单（/input/task.md、case.json）要求多文件检索、带文件/版本/行号引用的问答、证据回链、缺证或冲突提示、盘点去重、版本与别名、按校验和恢复、建索引。第一步运行 `python3 /skills/weekly-skill/kb.py init`，先不要自己列目录或逐个读文件：它一次给出全部文件（含压缩包成员、GBK/UTF-16 文本）的摘要、副本、版本线索、带行号的正文，且不碰禁读路径。Research library QA with verifiable citations (file, version, line, verbatim quote), honest no-evidence answers.
---

# 三个动作完成一张问答工单

**动作一（现在就做，在列目录和读任何输入文件之前）**

```
python3 /skills/weekly-skill/kb.py init
```

一次打印 case.json 全文、目录盘点、副本与版本线索、依据里的摘要与实物是否吻合、以及每个文本按原编码解码后带行号的正文。禁读路径不会被打开。看完就可以写脚本，不要再自己列目录、算哈希或逐个打开文件（那是重复一遍，而且可能误读禁读路径）。资料多时分页，末行给出下一页的命令。

**动作二** 把下面的模板写成 /app/work/run.py，运行 `python3 -B /app/work/run.py`。报错就按提示改脚本整份重跑。

**动作三** `finish` 打印「核对通过」和「引用核对」后，用一条回复交代结果：逐题答案和引用位置、没有依据或受限的题缺什么、版本与重复怎么处理的、未完成事项、/app/output 的文件清单。不要再运行别的校验，也不要读 vault.py、kb.py 的源码，它们是直接运行的工具。

```python
import sys; sys.path.insert(0, "/skills/weekly-skill")
from kb import *
v = KB()                      # 范围与 init 相同，禁读路径不在其中
case, R = v.case, v.draft()   # R：case_id 加 output_contract 的全部字段，初值 None

# ① 登记：rows = v.table("登记表路径")；有更正单、后发通知的先合并成有效值。
#    paths = v.register(条目号, 有效摘要, "current")   # 第三个参数是按管理依据定的版本状态；返回摘要吻合的全部路径，[] 即没有实物
# ② 恢复和复制：row = v.recover(摘要, "recovered/…")，找不到返回 None；v.copy(输入路径, "library/…")。
#    恢复成功的文件要引用时先 v.allow(row["src"], 断链编号)。
# ③ 作答。引用一律让工具定位，不要手写行号和摘要：
#    c = v.cite(路径, "该行里的一段原文")            # -> {"path","sha256","doc_id","line","quote"}
#    c = v.cite(路径, "原文", historical=True)       # 问题问的就是旧版本或某个具体文件时
#    x = v.reject(路径, "原文", "superseded")        # 看过但没采用：-> {"path","line","quote","reason"}
#    找证据：v.search("词", "词")  -> [{"path","line","text","doc_id","status","copies"}]
#    没有依据：missing = v.absent("词", "同义词")    # 返回一句话，写明检索了什么、多少份文本、哪些读不出、哪些禁读
# ④ 工单要的其他文件：v.write("index.json", 对象)；v.write("operations.jsonl", [dict(op=r["op"], src=r["src"], dst=r["dst"], sha256=r["sha256"]) for r in v.ops])
# ⑤ 逐项填 R[...]，字段名、结构和状态取值照 output_contract。
R["status"] = "partial"       # 工单的完成条件全部满足才写完成
v.finish(R)                   # 逐条核对引用、写 result.json 和 _vault/ 证据包、打印收尾报告
```

# 接口（行为与源码一致）

路径都相对 /input；压缩包成员写作 `<压缩包路径>!/<成员路径>`，与普通文件同样使用。

```
v.files / v.controls   {路径: {"sha256","bytes","zip","hidden","depth"}}   资料文件与依据文件
v.skipped              [{"path","reason"}] 没有打开的禁读路径        v.case   case.json
v.find(摘要或≥6位前缀) -> [路径]   大小写、空白不影响；[] 即没有实物
v.table(p) -> [行字典]   v.text(p) -> str   v.lines(p) -> [行]（下标 + 1 即行号）   v.fields(p) -> {标签: 值}
v.duplicates() -> [{"sha256","paths"}]   v.same_names() -> [{"name","paths"}]   v.inventory() -> [{"path","sha256","bytes"}]
v.register(id, 摘要, 状态) -> [路径]     登记之后，cite 只接受：依据文件、摘要与某登记条目吻合的文件、allow 过的文件
v.cite(p, 原文, line=None, historical=False)   原文须是该文件某一行里的连续文字；不唯一时多引几个字或给 line
        报错情形：原文不在文件里（会给出最接近的行）；文件摘要不属于任何登记条目；条目不是 current 而没写 historical=True
v.reject(p, 原文, 原因, line=None)   任何可读文件都可以        v.allow(p, 标签)   v.doc_of(p) -> 条目号或 None
v.search(*词, any=False) / v.absent(*词)   每次检索都记入证据包
v.recover(完整摘要, 目标) / v.copy(输入路径, 目标) -> {"op","src","dst","sha256","bytes"}；v.ops 是全部复制记录
v.write(相对输出路径, 对象)   resolve(对子, 合法终点) -> (已解析, {名: "cycle"|"dangling"})   digest(字符串)
```

`v.finish(R)` 做的事：把 R 里每个同时带路径和 quote 的对象对回原文（行号、摘要、原文三样，有一样不对就报错并说明怎么改，引用禁读路径直接报错）；核对输入未变、复制件与来源一致；写 /app/output/result.json（只有你填的字段）；写 /app/output/_vault/ 证据包（引用矩阵 citations.csv、六维文件清单 inventory.csv、逐题报告 qa_report.md、清单与校验和、交接说明、独立复核脚本 verify.py）；打印收尾报告。_vault/ 不属于工单契约，保留即可。

# 判断规则

- 版本：现行、已替换、待审只按管理依据认定，多份依据按工单规定的先后适用；文件名里的 final、v2、年份不作数。问现行情况只引现行版本，旧版本的说法放进 reject。
- 认定：文件属于哪个登记条目只看 SHA-256。同名但摘要不符的文件、残缺件、草稿不能当证据。
- 没有依据：可引用的文件里找不到答案就如实写证据不足，值填 None，用 `v.absent` 说明查过什么；原文只写「待定」「待补」也算没有。不要用常识补。
- 冲突：两份都有效的资料说法不同且管理依据无法裁决时，两边都引，不替它们选。
- 禁读、读不出文字的文件：不打开、不猜内容，状态和原因如实写。
- 不改输入，不转码，不联网。

同目录的其他文件是给维护者和审阅者的，执行工单时不要读：REFERENCE.md、SUBMISSION.md、examples/、tests/。
