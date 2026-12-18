## 条件与单位详例

调试时直接打印引文会缩写。用 dict(引文) 或 JSON 获取所有字段。

## 先按条款拆分

仅在依据指定了优先级与冲突处理方式时使用。将同一事项的不同版本、撤回及再撤回都放在 rules 内，按原文映射字段。日期用 YYYY-MM-DD。issued 不晚于 known，start ≤ on < end，空 end 不限。when 是等值条件的交集，* 不限。rank 越大越优先，无优先级均填 0。void 只撤回指定编号，撤回本身可被撤回。enabled 必须是布尔值。示意如下。

```python
rules=[dict(id=k,issued=发文日,start=生效日,end=止日,rank=级别,
            when={"站":站名},void=撤回目标或空串,enabled=已批准,
            refs=v.row(通知表,{"编号":k}),missing=缺件说明或空串) for ...]
d=v.decide(rules,{"站":站名},on=适用日,known=所问截止日,
           domains={"站":["甲","乙"]},context=条款引文列表)
```

缺条件填 None 或空串。domains 只写明确穷举的取值，省略则还考虑“其他”。不同分支胜出集合相同才选用。d.ids 为排序后的胜出编号列表。d.status 取 answered、conflict（并列）或 insufficient，d.missing 给出原因。若同级同义或另有裁决条款应先按依据处理。d.claim 含 context 和相关通知的 refs，可原样放进 claims 并补齐实物等证据。没有引文时为 None。判版成功仍要核对该行适用的必需证据。缺件用 missing 标在对应规则上，不要直接禁用它。

## 量纲与引文

```python
# x 与 u 用相同筛选取同行数值列和单位列
x,u=[v.cell(p,条件字典,c) for c in ("读数","单位")]
z=v.measure("x*t",x=(x,u),t=(v.number(引文,"3"),"min"),unit="mJ",places=4)
```

每个变量传 (v.cell 或 v.number 或同单位 v.group 的结果, 单位符号或同行单位格)。使用原始读数，% 自动除以 100，无量纲写 "1"。四则运算，先统一量纲，仅末步四舍五入。支持 µ/μ/u、m、k 等前缀和 W、J、s、min、h、m、g、L、mol、Pa、V、A 等，面积可写 mm² 或 mm^2，复合单位如 mW/cm²。z.value 和原样 z.claim 放同一题，另引判据。手填的单位、档位和公式仍需对原文。
