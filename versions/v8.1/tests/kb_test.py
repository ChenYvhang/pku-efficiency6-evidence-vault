"""Regression checks for kb.py (the citation layer). usage: python3 tests/kb_test.py [package-dir]
Fixtures are built in a temporary directory; nothing outside it is written."""
import contextlib, csv, hashlib, io, json, subprocess, sys, tempfile, zipfile
from pathlib import Path
sys.dont_write_bytecode = True
H = Path(__file__).resolve().parent
PKG = Path(sys.argv[1]) if len(sys.argv) > 1 else H.parent
sys.path.insert(0, str(PKG))
from kb import KB, save

passed = []
def ok(test, cond):
    assert cond, test
    passed.append(test)
def reject(test, f, word=None):
    try:
        f()
    except ValueError as e:
        assert word is None or word in str(e), (test, str(e))
        passed.append(test)
    else:
        raise AssertionError("unexpected success: " + test)
h = lambda b: hashlib.sha256(b).hexdigest()


def exercise(tmp):
    src, out, work = tmp / "input", tmp / "output", tmp / "work"
    V1 = "标题：采样规程\n版次：v1\n每点停留 30 秒。\n备注：见附表。\n".encode()
    V2 = b"\xff\xfe" + "标题：采样规程\r\n版次：v2\r\n每点停留 45 秒。\r\n备注：见附表。\r\n".encode("utf-16-le")
    DRAFT = "标题：采样规程（草稿）\n每点停留 60 秒。\n".encode()
    TABLE = "站位,读数\nH1,0.42\nH2,0.39\n".encode("gbk")
    files = {"docs/old/规程.txt": V1, "docs/new/规程.txt": V2, "docs/备份/规程 (副本).txt": V1, "docs/草稿.txt": DRAFT,
             "docs/图.jpg": b"\xff\xd8\xff\xe0" + bytes(range(256)) * 2, "docs/private/notes.txt": "保密：停留 99 秒。".encode(),
             "admin/登记.csv": ("id,sha256,名称\nS1," + h(V1) + ",规程 v1\nS2," + h(V2).upper() + ",规程 v2\n").encode(),
             "admin/通知.md": "# 通知\n\nS2 自发文之日起替换 S1。\n".encode()}
    for name, body in files.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(body)
    with zipfile.ZipFile(src / "docs/回传.zip", "w") as z:
        z.writestr("回传/读数表.csv", TABLE)
    save(src / "case.json", dict(case_id="kb-1", material_root="docs", admin_files=[{"path": "admin/登记.csv"}, {"path": "admin/通知.md"}],
                                 restricted_paths=[{"path": "docs/private/"}],
                                 questions=[{"id": "Q1", "question": "现行规程每点停留多少秒？"}],
                                 output_contract={"result.json": {"case_id": "string", "status": "complete | partial", "answers": []}}))
    (src / "task.md").write_text("docs/private 不得读取。", encoding="utf8")
    make = lambda o="output", w="work": KB(src, tmp / o, tmp / w)
    v = make()
    member = "docs/回传.zip!/回传/读数表.csv"
    ok("lines in any encoding and in archive members", v.lines("docs/new/规程.txt")[2] == "每点停留 45 秒。" and v.lines(member)[1] == "H1,0.42")
    reject("binary files have no lines", lambda: v.lines("docs/图.jpg"), "读不出文字")
    reject("off-limits files are outside the inventory", lambda: v.lines("docs/private/notes.txt"))

    c = v.cite("docs/new/规程.txt", "停留 45 秒")
    ok("cite before any registration", c == dict(path="docs/new/规程.txt", sha256=h(V2), doc_id=None, line=3, quote="停留 45 秒"))
    ok("blank differences fall back to the whole line", v.cite("docs/new/规程.txt", "每点停留  45  秒。")["quote"] == "每点停留 45 秒。")
    reject("a quote that is not there names the nearest line", lambda: v.cite("docs/new/规程.txt", "每点停留 50 秒"), "最接近的是第 3 行")
    reject("a quote that spans two lines", lambda: v.cite("docs/new/规程.txt", "版次：v2 每点停留"), "跨了两行")
    reject("an ambiguous quote needs more words or a line", lambda: v.cite("admin/登记.csv", "规程 v"), "出现在第")
    ok("line= settles an ambiguous quote", v.cite("admin/登记.csv", "规程 v", line=3)["line"] == 3)
    reject("line= that does not hold the quote", lambda: v.cite("docs/new/规程.txt", "停留 45 秒", line=2), "不在第 2 行")

    ok("register returns every copy", v.register("S1", h(V1), "superseded") == ["docs/old/规程.txt", "docs/备份/规程 (副本).txt"]
       and v.register("S2", "  " + h(V2).upper(), "current") == ["docs/new/规程.txt"] and v.doc_of("docs/备份/规程 (副本).txt") == "S1")
    ok("cite fills the registered id", v.cite("docs/new/规程.txt", "停留 45 秒")["doc_id"] == "S2")
    reject("a superseded item is refused for a current answer", lambda: v.cite("docs/old/规程.txt", "停留 30 秒"), "不是现行版")
    ok("historical=True allows it", v.cite("docs/old/规程.txt", "停留 30 秒", historical=True)["doc_id"] == "S1")
    reject("an unregistered file is not evidence", lambda: v.cite("docs/草稿.txt", "停留 60 秒"), "不能当证据")
    ok("reject records unused evidence", v.reject("docs/草稿.txt", "停留 60 秒", "draft") == dict(path="docs/草稿.txt", line=2, quote="停留 60 秒", reason="draft"))
    ok("administrative files stay citable", v.cite("admin/通知.md", "替换 S1")["doc_id"] is None)
    reject("archive member not registered", lambda: v.cite(member, "H1,0.42"), "不能当证据")
    v.allow(member, "L1")
    ok("allow makes a recovered file citable", v.cite(member, "H1,0.42") == dict(path=member, sha256=h(TABLE), doc_id="L1", line=2, quote="H1,0.42"))

    hits = v.search("停留")
    ok("search collapses copies and labels versions", {(x["path"], x["line"], x["doc_id"], x["status"], x["copies"]) for x in hits} ==
       {("docs/old/规程.txt", 3, "S1", "superseded", 2), ("docs/new/规程.txt", 3, "S2", "current", 1), ("docs/草稿.txt", 2, None, None, 1)}
       and len(hits) == 3)
    ok("search all / any", len(v.search("停留", "45")) == 1 and len(v.search("0.42", "版次", any=True)) == 3)
    gone = v.absent("海拔", "altitude")
    ok("absent names terms, scope, unreadable and off-limits", "「海拔」「altitude」" in gone and "没有任何一行提到" in gone
       and "图.jpg" in gone and "docs/private" in gone and v.searches[-1]["hits"] == 0 and "99" not in json.dumps(v.searches, ensure_ascii=False))
    ok("expanded archive is not a failed read", v.searches[-1]["archives_expanded"] == ["docs/回传.zip"]
       and "docs/回传.zip" not in v.searches[-1]["unreadable"])
    both = make("both", "both-work")
    both.register("A", h(V2), "superseded")
    both.register("B", h(V2))
    reject("same digest across ids requires choice", lambda: both.cite("docs/new/规程.txt", line=3), "doc_id")
    reject("explicit id keeps version check", lambda: both.cite("docs/new/规程.txt", line=3, doc_id="A"), "不是现行版")
    ok("cite by full line after resolving ambiguity", both.cite("docs/new/规程.txt", line=3, doc_id="B")["quote"] == "每点停留 45 秒。")
    both.allow("docs/old/规程.txt", "Recovered")
    reject("allow does not approve other paths", lambda: both.cite("docs/备份/规程 (副本).txt", line=3), "不能当证据")

    def result(cites, rejected=()):
        return dict(case_id="kb-1", status="partial", answers=[dict(id="Q1", status="answered", value=45,
                    claims=[dict(text="现行版规定 45 秒", citations=cites)], rejected=list(rejected), missing=None)])
    good = v.cite("docs/new/规程.txt", "停留 45 秒")
    reject("finish: wrong line", lambda: make("o1", "w1").finish(result([dict(good, line=2)])), "不在第 2 行")
    reject("finish: quote not in file", lambda: make("o1", "w1").finish(result([dict(good, quote="停留 46 秒")])), "最接近的是第 3 行")
    reject("finish: wrong sha256", lambda: make("o1", "w1").finish(result([dict(good, sha256="0" * 64)])), "实际摘要")
    reject("finish: citation into an off-limits path", lambda: make("o1", "w1").finish(
        result([dict(path="docs/private/notes.txt", line=1, quote="停留 99 秒")])), "禁读路径")
    reject("finish: unknown path", lambda: make("o1", "w1").finish(result([dict(path="docs/none.txt", line=1, quote="停留")])), "不在授权盘点里")
    ok("failed citation check leaves the placeholder untouched", not (tmp / "o1/result.json").exists() or
       json.loads((tmp / "o1/result.json").read_text(encoding="utf8")).get("answers") is None)

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = v.finish(result([good, v.cite("docs/old/规程.txt", "停留 30 秒", historical=True), dict(path="admin/通知.md", quote="替换 S1", line=None, sha256=None)],
                              [v.reject("docs/草稿.txt", "停留 60 秒", "draft")]))
    said = buf.getvalue()
    pack = out / "_vault"
    ok("finish reports the citation check and asks for the final reply", "引用核对" in said and "4 处引用（支持 3，未采用 1）" in said
       and "最后一步" in said and "提醒" not in said and got["citations"] == 4)
    ok("result.json holds only the given fields", set(json.loads((out / "result.json").read_text(encoding="utf8"))) == {"case_id", "status", "answers"})
    ok("evidence pack", all((pack / n).is_file() for n in ("citations.json", "citations.csv", "inventory.csv", "qa_report.md", "searches.jsonl",
                                                             "verify.py", "manifest.json", "HANDOFF.md")))
    rows = list(csv.DictReader((pack / "citations.csv").open(encoding="utf8")))
    ok("citation matrix", [(r["item"], r["role"], r["line"], r["doc_id"], r["version_status"]) for r in rows] ==
       [("Q1", "support", "3", "S2", "current"), ("Q1", "support", "3", "S1", "superseded"), ("Q1", "support", "3", "", ""), ("Q1", "rejected", "2", "", "")])
    inv = {r["path"]: r for r in csv.DictReader((pack / "inventory.csv").open(encoding="utf8"))}
    ok("six-dimension inventory", inv["docs/new/规程.txt"]["encoding"] == "utf-16" and inv["docs/new/规程.txt"]["registered_as"] == "S2"
       and inv["docs/old/规程.txt"]["duplicate_group"] == inv["docs/备份/规程 (副本).txt"]["duplicate_group"] != ""
       and inv["docs/old/规程.txt"]["same_name_other_content"] == "yes" and inv[member]["source"].startswith("archive member of")
       and inv["docs/private"]["access"].startswith("not opened") and inv["docs/private"]["sha256"] == ""
       and inv["admin/登记.csv"]["source"] == "administrative record" and "docs/private/notes.txt" not in inv)
    report = (pack / "qa_report.md").read_text(encoding="utf8")
    ok("question report", "### Q1　现行规程每点停留多少秒？" in report and "第 3 行 [S2，current]：「停留 45 秒」" in report
       and "未采用（draft）" in report and "海拔、altitude" in report)
    run = lambda *a: subprocess.run([sys.executable, "-B", *map(str, a)], capture_output=True, text=True, encoding="utf8")
    r = run(pack / "verify.py", "--input", src)
    ok("stand-alone verify passes on the delivery", r.returncode == 0 and "checked 4 citations" in r.stdout and "all good" in r.stdout)
    cj = json.loads((pack / "citations.json").read_text(encoding="utf8"))
    cj["citations"][0]["line"] = 2
    (pack / "citations.json").write_text(json.dumps(cj, ensure_ascii=False), encoding="utf8")
    r = run(pack / "verify.py", "--input", src)
    ok("stand-alone verify catches a wrong line", r.returncode == 1 and "quote not found there" in r.stdout)

    warned = make("o2", "w2")
    warned.register("S1", h(V1), "superseded")
    warned.register("S2", h(V2), "current")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        warned.finish(result([dict(path="docs/old/规程.txt", quote="停留 30 秒", line=3), dict(path="docs/草稿.txt", quote="停留 60 秒", line=2)]))
    ok("hand-written citations of stale or unregistered files are flagged", "版本状态是 superseded" in buf.getvalue()
       and "却被当作证据" in buf.getvalue())

    cli = run(PKG / "kb.py", "init", "--src", src, "--out", tmp / "o3", "--work", tmp / "w3")
    ok("init prints every fact and opens nothing off-limits", cli.returncode == 0 and "【evidence-vault init】" in cli.stdout
       and "每点停留 45 秒" in cli.stdout and "未打开 docs/private" in cli.stdout and "99 秒" not in cli.stdout)
    ok("custom init reads task and reports correct work folder", "docs/private 不得读取。" in cli.stdout
       and str(tmp / "w3/run.py") in cli.stdout and "/app/work/run.py" not in cli.stdout)
    cli = run(PKG / "kb.py", "search", "停留", "--src", src, "--out", tmp / "o3", "--work", tmp / "w3")
    ok("search command", cli.returncode == 0 and "docs/new/规程.txt:3" in cli.stdout and "3 处命中" in cli.stdout)
    bare = tmp / "bare"
    save(bare / "case.json", dict(case_id=1, restricted_paths=[], output_contract={"answers":"answered | restricted"}))
    (bare / "a.txt").write_text("open sample", encoding="utf8")
    kb = KB(bare, tmp / "o4", tmp / "w4")
    ok("empty restrictions or a status enum alone do not block the task", set(kb.files) == {"a.txt"})
    (bare / "task.md").write_text("a.txt 禁读", encoding="utf8")
    reject("an unresolved instruction blocks inventory", lambda: KB(bare, tmp / "o4", tmp / "w4"), "--skip")
    cli = run(PKG / "kb.py", "init", "--src", bare, "--out", tmp / "o4", "--work", tmp / "w4", "--skip", "a.txt")
    ok("task-only manual restriction retained across commands", cli.returncode == 0 and "open sample" not in cli.stdout
       and not KB(bare, tmp / "o4", tmp / "w4").search("open"))
    (bare / "task.md").write_text("a.txt 仍禁读。", encoding="utf8")
    reject("changed task cannot reuse earlier confirmation", lambda: KB(bare, tmp / "o4", tmp / "w4"), "--skip")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d))
    print(len(passed), "checks passed")
