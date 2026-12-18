# 常用接口

v=Desk(台账路径) 核对 id,sha256，编号自动对应到原件和 ZIP 成员。v.case 是工单。v.read(id) 为字符串行列表。v.scan(id) 返回 (首物理行号,字符串字典)，跳过表头及开头注释。行号从 1 起。

v.add(题号,值,说明,(方法文件路径,行号),...) 可接多条证据，多个行号可放在同一元组。传 v.m 结果或四则表达式时自动补表头、入选首尾和关键行。单项 x.info 提供 n、used（入选首行闭区间列表）、missing_count、groups、pairs 等适用项。输入需是完整原值，给 places 才做最后舍入。v.done() 写出结果并独立复核，不再改文件。

少用的接口按需查 references 目录。统计参数看 statistics.md，表格版本看 tables.md，单位与撤回看 decisions.md，登记和计算看 formulas.md，授权和读取看 files.md，验收看 review.md。