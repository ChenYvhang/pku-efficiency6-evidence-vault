# V14 速查

先确认授权及工单范围。额外附件写入 v.out，交给 v.done() 校验。按摘要定位用 v.find(摘要)，恢复用 v.recover(摘要,相对输出路径)，保留日志。v.result 可填写额外输出字段，务必满足原始契约。

用 v.n(ref,rows=None,by=None,sheet=None,where=None,first=False) 计行、按一个或多个非空键分组计数或取首行号。by 为字符串或列名列表，和 first 二选一。rows 只接受原表物理行号，省略则用全表。空列表不能作为筛选规则，需给原表的 where 等值条件或解释缺口。

v.match(left,right,keys,op="in",rows=None,other=None,fields=(),numeric=False) 支持同表两段、两表、两个工作表。left/right 是编号、路径或 (编号,工作表)，keys 是键列列表。左行用 rows，右行用 other。默认只去字段首尾空白。所有键都按数值比较时加 numeric=True，勿用于有前导零的编号。
- in 与 out 逐行计左侧存在或不存在于右侧的键，右侧重复不放大数量。first 返回左侧最早命中物理行号，无命中应按工单处理缺证。
- same 以键和重复次数比较两个集合，忽略行序，返回 1 或 0。全表比较请传全部列。changed 加 fields 列表，仅统计两边唯一配对且指定列文本变化的记录，重键拒绝猜配。
- n、m、match 返回可混合运算的统计对象。将它们直接交给 add。x.info 给单个操作数的样本行段等信息，x.value 只用于断言和解释。入选行段能重取样本，不能单独证明由脚本给出的筛选口径正确。涉及收入、退出、阈值跨越时同时比较全表和入选样本。



desk.py 默认仅展示材料。若两份工单都未读，用 --job。仅缺 case.json 加 --case，仅缺 task.md 加 --task。kb.py init 仍为全文入口。desk.py --api scan m add 只查指定签名。所有预览中的行号以源文件为准。

v=Desk(台账路径) 核对 id,sha256。v.scan(编号,sheet="工作表") 给 (实际行号,字符串字典)，Excel 仅读可见静态值。v.sheets(编号) 列出含静态值的可见表。按地址引用时，来源元组传 (编号,"表名!A1","表名!C2")。v.m(编号,列名,方法,sheet="表名",rows=升序物理行号) 支持统计和四则运算，自动带相关表头、边界与极值证据。

d=v.align(左,右,键列列表,比较列列表) 两边传编号或 (编号,表名)。只按去两侧空白后的字段原文精确匹配。d.matches 和 d.changed 为唯一行号对，d.left_only、d.right_only 仅含对侧不存在的键对应的行号。d.ambiguous 保留两侧的多行候选，d.same_bag 比较键及次数，d.same_order 另核顺序。需要全行比较时用全部列作键。不同精度、坐标、模糊匹配须另行处理。

每题把统计对象直接交给 v.add。可传多个 (编号或路径,行号,...)。冲突写明双方，缺证保留空值。缺证或冲突题允许传统一 places，值须为 None 且必须给 missing，原样保留 null。v.done() 写盘并复核。更复杂的登记、公式、版本和统计参数按需查 references 下相应专题。
