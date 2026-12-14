# evidence-vault：带版本和行号引用的科研资料库问答 Skill

北大接招学术效率赛第六期，「带版本和段落引用的科研知识库问答」一题（The Playground，`challenge-80dd5ddc`）的参赛作品。

它处理这样一类工单：给定一批只读资料、几份管理依据（登记表、更正单、别名表、换版通知）和一组问题，整理出哪些文件可以当证据，逐题作答，每个论断给出文件、版本、行号和逐字原文；没有依据的如实说没有并写明查过什么；最后交出别人不用本工具也能复核的记录。

## 文件

| 文件 | 用途 |
|---|---|
| [SKILL.md](SKILL.md) | Skill 入口：三个动作、脚本模板、接口、判断规则 |
| [kb.py](kb.py) | 引用层：登记、引用定位、未采用的证据、检索记录、引用核对、证据包 |
| [vault.py](vault.py) | 引擎：盘点、压缩包成员、编码识别、摘要比对、带回读校验的复制 |
| [REFERENCE.md](REFERENCE.md) | 命令行、引用规则、证据包字段、异常处置表、限制、维护 |
| [SUBMISSION.md](SUBMISSION.md) | 作品说明：好任务、好作品、好效果，含与基础 Agent 的对照数据和局限 |
| [benchmark/](benchmark) | 一套可复用的小题集：造题脚本、金标准、评分器、评分表、自检 |
| [examples/kbqa-mini/run.py](examples/kbqa-mini/run.py) | 用接口解这套题的完整脚本 |
| [tests/](tests) | 回归测试 |

Python 3.9 及以上，只用标准库，不联网，无需安装。

## 试一下

```sh
python3 benchmark/make_case.py /tmp/kbqa                       # 生成小题集：/tmp/kbqa/input 和金标准 gold.json
python3 examples/kbqa-mini/run.py /tmp/kbqa/input /tmp/kbqa/out /tmp/kbqa/work
python3 /tmp/kbqa/out/_vault/verify.py --input /tmp/kbqa/input  # 不依赖本工具的独立复核
python3 benchmark/grade.py /tmp/kbqa /tmp/kbqa/out             # 按评分表打分
python3 tests/kb_test.py && python3 tests/guard_test.py
python3 benchmark/run_benchmark.py                             # 参考解和六个错误变体的分数
```

小题集是合成材料，输出是示例，不是比赛正式案例的结果。

## 作为 Skill 使用

把本目录放到 Agent 的 Skill 目录下（比赛环境是 `/skills/weekly-skill`），Agent 读 `SKILL.md` 后按三个动作执行：先运行 `kb.py init`，再按模板写一个脚本，最后看 `finish` 打印的核对结果并给出最终回复。

## 说明

- 对照数据、适用范围和已知局限见 [SUBMISSION.md](SUBMISSION.md)。本地对照里没有测出答案正确性上的增益；在评测用的 deepseek-flash 上测出的是模型请求数、耗时和输出 token 约减半，且交付可独立复核。
- 平台成绩以比赛平台公布的为准，本仓库不自报分数。
- MIT 许可证，见 [LICENSE](LICENSE)。
