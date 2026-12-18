"""示例：用 evidence-vault 解 kbqa-mini 这套题（benchmark/make_case.py 生成）。
用法：python3 run.py <输入目录> <输出目录> <工作目录>      评测环境里三个目录是 /input、/app/output、/app/work"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))      # 评测环境里写 "/skills/weekly-skill"
from kb import *

v = KB(*sys.argv[1:4])
case, R = v.case, v.draft()

# 登记：摘要来自登记表；版本状态按两份通知，后发的撤销了先发的那一条
reg = {r["doc_id"]: r for r in v.table("admin/登记表.csv")}
state = {"P1": "superseded", "P2": "current", "N1": "current"}
paths = {d: v.register(d, reg[d]["SHA-256"], state[d]) for d in reg}
R["evidence_library"] = [dict(doc_id=d, sha256=digest(reg[d]["SHA-256"]), version_status=state[d], citable=bool(paths[d]), paths=paths[d]) for d in reg]
R["skipped"] = [dict(path=s["path"], reason="工单声明禁读，未打开") for s in v.skipped]

# 断链按摘要找回；找回的文件登记为可引用
link = case["broken_links"][0]
got = v.recover(link["sha256"], link["restore_to"])
table = v.allow(got["src"], link["link_id"])

def answer(qid, status, value, claims=(), rejected=(), missing=None):
    return dict(id=qid, status=status, value=value, claims=[dict(text=t, citations=c) for t, c in claims], rejected=list(rejected), missing=missing)

p1, p2, note = paths["P1"][0], paths["P2"][0], paths["N1"][0]
R["answers"] = [
    answer("Q1", "answered", 0.22, [("现行的 v2 规定用 0.22 μm 滤膜。", [v.cite(p2, "0.22 μm 滤膜")]),
                                     ("第二份通知让 v2 替换了 v1。", [v.cite("admin/换版通知_2024-06.md", "规程 v2 替换 v1")])],
           [v.reject(p1, "0.45 μm 滤膜", "superseded"), v.reject("materials/草稿/过滤规程.txt", "0.10 μm 滤膜", "draft，未登记")]),
    answer("Q2", "answered", 48, [("v1 规定不超过 48 小时。", [v.cite(p1, "不超过 48 小时", historical=True)])]),
    answer("Q3", "answered", 7.9, [("回传的读数表里 W2 是 7.9 NTU。", [v.cite(table, "W2,7.9")])]),
    answer("Q4", "insufficient", None, missing="现场记录只写了「仪器编号：待补」。" + v.absent("仪器编号", "仪器")),
    answer("Q5", "insufficient", None, missing="授权材料未给出联系人人数，未推测个人目录内容。" + v.absent("联系人", "人数")),
    answer("Q6", "unreadable", None, missing="IMG_0506.jpg 是图片，读不出文字，需要人工查看或 OCR。"),
]
R["uncertainties"] = ["Q4 仪器编号待补，Q5 授权资料中未找到人数，Q6 图片未提取文字"]
R["status"] = "partial"
v.finish(R)
