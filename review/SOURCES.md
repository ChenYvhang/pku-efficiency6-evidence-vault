# 资料与处理

## 城市出行

Fanaee-T, H. (2013). [Bike Sharing](https://doi.org/10.24432/C5W894). UCI Machine Learning Repository. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [数据页](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset) · [原件 bike.zip](https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip)。

保留 hour.csv 与 day.csv 的原始字节。改用不同目录下的相同文件名，以便测试按摘要选源。取说明文本的物理行 70、73、85 组成三行变量词典，统一为 LF。日期、完整日标准、旧方案与修订案、门槛、权重及敏感性均是本地设计。分析仅反映按指定条件筛选后的租借记录，不能用于推断天气的因果关系。

## 野外调查

Palmer Station Antarctica LTER 与 K. Gorman (2020)，Environmental Data Initiative。[Adélie](https://doi.org/10.6073/pasta/98b16d7d563f265cb52372c8ca99e60f)、[Gentoo](https://doi.org/10.6073/pasta/7fca67fb28d56ee2ffa3d9370ebda689)、[Chinstrap](https://doi.org/10.6073/pasta/c14dfcfada8ea13a17536e73eb6fbe9e)。原始研究见 [Gorman、Williams 与 Fraser，2014](https://doi.org/10.1371/journal.pone.0090081)。采用 Horst、Hill 与 Gorman 整理的 [palmerpenguins](https://allisonhorst.github.io/palmerpenguins/) 发布表，数据采用 [CC0](https://creativecommons.org/publicdomain/zero/1.0/)。

取 [penguins_raw.csv](https://raw.githubusercontent.com/allisonhorst/palmerpenguins/main/inst/extdata/penguins_raw.csv) 和 [penguins.csv](https://raw.githubusercontent.com/allisonhorst/palmerpenguins/main/inst/extdata/penguins.csv) 原始字节，仅在工单包内更改路径。两份表核对年份、物种、岛屿和体重后按行对应。跨调查复用编号不等于确认同一个体。完整性规则、分组、比较窗口和门槛均由本地工单设定，不代表原论文分析。

## 复现与许可

inputs.json 记录上游原件 SHA-256。文件名与摘要都须核对。将原件放入 raw 后，在独立空目录执行 cases.py 生成输入和金标准。用 check_inputs.py 直接读取各工单原件并以 SQL、十进制核实每一项。A、B 两批采用同一来源，改变日期或调查年度窗口及门槛，不能当作独立研究队列。机构未参与、委托或背书本次测试。作品代码的 MIT 许可不改变数据许可。
