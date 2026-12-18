# V13.1 速查

desk.py 默认仅展示材料。若两份工单都未读，用 --job。仅缺 case.json 加 --case，仅缺 task.md 加 --task。kb.py init 仍为全文入口。desk.py --api scan m add 只查指定签名。所有预览中的行号以源文件为准。

v=Desk(台账路径) 核对 id,sha256。v.scan(编号,sheet="工作表") 给 (实际行号,字符串字典)，Excel 仅读可见静态值。v.sheets(编号) 列出含静态值的可见表。按地址引用时，来源元组传 (编号,"表名!A1","表名!C2")。v.m(编号,列名,方法,sheet="表名",rows=升序物理行号) 支持统计和四则运算，自动带相关表头、边界与极值证据。

d=v.align(左,右,键列列表,比较列列表) 两边传编号或 (编号,表名)。只按去两侧空白后的字段原文精确匹配。d.matches 和 d.changed 为唯一行号对，d.left_only、d.right_only 仅含对侧不存在的键对应的行号。d.ambiguous 保留两侧的多行候选，d.same_bag 比较键及次数，d.same_order 另核顺序。需要全行比较时用全部列作键。不同精度、坐标、模糊匹配须另行处理。

每题把统计对象直接交给 v.add。可传多个 (编号或路径,行号,...)。冲突写明双方，缺证保留空值。缺证或冲突题允许传统一 places，值须为 None 且必须给 missing，原样保留 null。v.done() 写盘并复核。更复杂的登记、公式、版本和统计参数按需查 references 下相应专题。
