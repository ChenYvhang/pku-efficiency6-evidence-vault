# evidence-vault 2.0 参考手册

执行工单只需 SKILL.md。本页供维护、复用和审阅时查阅。

## 1. 组成与依赖

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口：三个动作、脚本模板、接口、判断规则 |
| `kb.py` | 引用层：登记、引用定位、未采用证据、检索记录、引用核对、证据包；命令行 `init`、`search`、`verify` |
| `vault.py` | 引擎（archive-vault 12.0）：盘点、压缩包成员、编码识别、摘要比对、带回读校验的复制、清单与交接说明 |
| `REFERENCE.md`、`SUBMISSION.md` | 本手册；作品说明 |
| `benchmark/` | 一套可复用的小题集：造题脚本、金标准、评分器、评分表 |
| `examples/kbqa-mini/` | 用接口解这套题的完整脚本和示例输出 |
| `tests/` | 回归测试：`kb_test.py`（引用层）、`guard_test.py`（引擎） |
| `GITHUB_URL.txt`、`LICENSE` | 公开仓库地址（第一行）；MIT 许可证 |

Python 3.9 及以上，只用标准库，不联网，无需安装。评测环境里 Skill 在 `/skills/weekly-skill`，输入 `/input`，工作区 `/app/work`，交付 `/app/output`；别处使用时传 `KB(src, out, work)` 或命令行 `--src --out --work`。

## 2. 命令行

| 命令 | 作用 |
|---|---|
| `kb.py init [--skip P…] [--page N]` | 打印 case.json 和全部事实：目录盘点、副本组、同名异文、转码件、残缺件、依据里的摘要与实物是否吻合、别名链、每个文本解码后带行号的正文。禁读路径不打开。全文另存 `work/vault_facts.md` |
| `kb.py search 词 [词…]` | 逐行检索全部可读文本，同内容的副本只列一次；检索记入 `work/kb_searches.jsonl` |
| `kb.py verify [输出目录] [--src 输入目录]` | 运行交付里的 `_vault/verify.py` |

范围由 case.json 的键名推出：键名含 restrict、forbid、private、禁、无权 等字样的，其下的路径不打开；case.json 写到的、实际存在的文件算依据文件。工单提到禁读而识别不出路径时，`init` 不打开任何资料，要求用 `--skip` 写明。

## 3. 引用的规则

一条引用是 `{path, sha256, doc_id, line, quote}`：

- `path` 相对输入根；压缩包成员写作 `<压缩包路径>!/<成员路径>`，成员名还原为可读名称。
- `sha256` 是该文件（或成员）全部字节的摘要。
- `line` 是该文件按原编码解码后的行号，从 1 开始；行的切分与 Python 的 `str.splitlines()` 一致。
- `quote` 是该行里连续的原文。比对时把连续空白当作一个空格，其余逐字。
- `doc_id` 是 `register` 登记过的条目号；管理依据为 None；`allow` 过的文件是调用时给的标签。

`v.cite` 的拒绝条件按顺序是：路径不在盘点里（含禁读）；文件读不出文字；原文不在任何一行（报错里给出最接近的行）；原文跨行；原文出现在多行而没有给 `line`；已经调用过 `register` 而文件摘要不属于任何登记条目、也没有 `allow`；条目的版本状态不是 current 而没有写 `historical=True`。

`v.finish` 对 result 里**所有**同时带路径键（path、file、file_path、source_path、source_file）和原文键（quote、verbatim_quote、原文、excerpt）的对象重新核对一遍，不管它是不是 `v.cite` 产生的。路径、行号、摘要、原文有一样不对就报错，不写 result.json。带 `reason` 键的对象算「未采用的证据」，只核对原文，不做版本检查。手写的引用如果落在已替换、待审或未登记的文件上，只给提醒，不阻断。

## 4. 证据包（`/app/output/_vault/`）

| 文件 | 内容 |
|---|---|
| `citations.json` | 每条引用：所在的 JSON 位置、所属题号、支持或未采用、路径、行号、原文、摘要、条目号、版本状态、解码用的编码、不依赖本工具就能取到字节的定位（输入根下的文件加压缩包成员序号）；另有登记表和全部检索记录 |
| `citations.csv` | 引用矩阵，一行一条 |
| `inventory.csv` | 每个输入路径一行，十五列：文件类型、编码、字节数、摘要、目录深度、顶层目录、副本组、是否同名异文、对应的登记条目、版本状态、访问情况（已读、未打开及原因、读取失败及原因）、权限位、来源（普通文件、某压缩包的成员、管理依据）、是否隐藏 |
| `qa_report.md` | 逐题：状态、答案、每条引用的文件、行号、条目与版本、原文；未采用的证据及原因；登记条目与实物对照；检索记录；复核命令 |
| `searches.jsonl` | 每次 `search`、`absent` 的词、方式、检索的文本数、命中数、读不出文字的文件、未检索的禁读路径 |
| `verify.py` | 独立复核脚本，只需 Python 3：逐条取出被引用的字节，核对摘要，按记录的编码解码，在记录的行里找原文；逐个核对交付文件的摘要。退出码 0 表示全部一致 |
| `manifest.json`、`manifest-sha256.txt`、`audit.json`、`HANDOFF.md`、`run.py` | 引擎写的清单、校验和、审计记录、交接说明和本次脚本副本 |

result.json 只包含脚本填的字段，工具不往里加任何键。

## 5. 异常处置表

| 情况 | 工具行为 | 记录在哪 |
|---|---|---|
| 禁读目录或文件 | 不打开、不哈希、不解包；`cite`、`reject`、`search` 都碰不到；result 里出现指向它的引用时 `finish` 报错 | `inventory.csv` 的 access 列、`audit.json` |
| 读不出文字的文件（图片、二进制、扫描件） | 照常盘点和算摘要；`lines`、`cite` 报错；`search`、`absent` 把它列为没有检索到的文件 | `searches.jsonl` 的 unreadable |
| 压缩包成员名不是 UTF-8 | 依次按 UTF-8、GB18030 还原 | `audit.json` |
| GBK、UTF-16 文本 | 识别后解码，行号按解码后的文本算；复制时字节不变 | `inventory.csv` 的 encoding 列 |
| 同名但摘要不符、转码件、残缺件 | `init` 单独列出；登记之后不能被 `cite` | 由脚本按工单登记 |
| 引用了已替换或待审的版本 | `cite` 报错，除非 `historical=True` | `citations.csv` 的 version_status 列 |
| 知识库里没有答案 | `absent` 返回一句带检索范围的话 | `searches.jsonl`、`qa_report.md` |
| 按摘要找不到失联文件 | `recover` 返回 None，不顶替 | `audit.json` |
| 引用的原文、行号或摘要不对 | `finish` 报错，逐条说明应改成什么 | 终端 |
| 运行中输入被改动、交付文件缺失或被改 | `finish` 存成 partial 并报错 | `audit.json` |

## 6. 限制

- 检索是逐行的字面匹配，不做同义词扩展；换一种说法的内容要自己换词再搜。`absent` 只说明这些词没有出现，不证明事实不存在。
- 引用的粒度是一行。跨行的句子要拆成几条引用。
- 工具只核对原文是否在那一行，不判断这句原文是否真的支持答案。
- 版本状态由脚本按管理依据登记；工具不从文件名、时间或相似度推断。
- 不解析 PDF、Office、图像的内容；只展开 zip。编码识别限于 UTF-8、UTF-16、UTF-32、GB18030。
- 范围识别依赖 case.json 的键名，键名不常见时要用 `--skip` 指明。

## 7. 维护

- 改动后运行 `python3 tests/kb_test.py`、`python3 tests/guard_test.py` 和 `python3 benchmark/run_benchmark.py`。
- `vault.py` 与第一题的作品共用同一份引擎；升级引擎时整份替换该文件，再跑上面三条命令。
- 新增接口前先在一份没见过的工单上比较「不用工具」和「用工具」的首次交付和请求数。
