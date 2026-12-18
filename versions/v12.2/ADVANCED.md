v.m 统计时传入原表编号、列名和方法。以下都是可复算的对象。
```python
# q=dict(by="组",minimum=5,missing="NA")
# x=v.m("D","值","mean",**q)   # 每组合格后取组均值等权
# y=v.m("D","值","pooled",**q) # 同一批合格组直接合并所有行
# g=v.m("D","值","groups",**q) # 合格组数。count 为合格行数
# z=v.m("D","值","wmean",weight="权重") # 全部权重必须为正
# a=v.m("D","值","lag1",clock="日期",step=1) # 相邻自然日
# b=v.m("D","值","lag1",clock="日期",step=1,bridge=True) # 相邻记录
# v.add("题号",a-b,"解释",("方法路径",2),places=6)
```

lag1 使用全局均值与全部离差平方和，pairs 给实际配对数。clock 可为 YYYY-MM-DD（天）、带偏移时间戳（秒）或数字。省略 clock 和 step 按源表记录顺序，默认不跨缺口。x.info 含 n、used 行段等，x.value 是供比较的 Decimal，算式和交付使用对象本身。可用 f"{x:.4f}"。另有 v.stat(编号,升序行号,方法,places=位数) 用于纯数字文件。

Excel 用 t=v.rows(v.path(id),sheet="表名",header=["列名"])，r.refs("列名") 包含表头和 cell 地址。t.latest(["键"],"修次",drop={"状态":"撤回"}) 先选最高版再排撤回。Word 按正文非空段。ZIP 用 包.zip!/成员。先勘误再登记。其他输出契约改用 v.plan、v.finish。完整手册见 REFERENCE.md。