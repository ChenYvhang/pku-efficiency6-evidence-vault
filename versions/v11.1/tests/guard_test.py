"""Regression checks for vault.py. usage: python3 tests/guard_test.py [package-dir]
Fixtures are built in a temporary directory; nothing outside it is written. (The engine is shared with the
archive-vault package; this copy leaves out the check that reruns that package's own example.)"""
import errno, hashlib, io, json, os, shutil, struct, subprocess, sys, tempfile, zipfile, zlib
from pathlib import Path
from unittest.mock import patch
H = Path(__file__).resolve().parent
PKG = Path(sys.argv[1]) if len(sys.argv) > 1 else H.parent
sys.path.insert(0, str(PKG))
from vault import (Vault, decode, demo, diff, digest, facts, fields, one, place, read, resolve, reverse, save, scope, seal, sha,
                   table, text, verify)

passed = []
def reject(test, f, exception=(ValueError, KeyError, OSError)):
    try:
        f()
    except exception:
        passed.append(test)
    else:
        raise AssertionError("unexpected success: " + test)
def ok(test, cond):
    assert cond, test
    passed.append(test)

def rawzip(entries, enc="gbk"):
    """Stored ZIP whose member names are raw `enc` bytes without the UTF-8 flag (as Chinese Windows tools write)."""
    body, central = b"", b""
    for name, data in entries:
        nb, crc, off = name.encode(enc), zlib.crc32(data) & 0xFFFFFFFF, len(body)
        body += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0x5921, crc, len(data), len(data), len(nb), 0) + nb + data
        central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 0, 0, 0x5921, crc, len(data), len(data),
                               len(nb), 0, 0, 0, 0, 0x20, off) + nb
    return body + central + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries), len(central), len(body), 0)

def h(b):
    return hashlib.sha256(b).hexdigest()

def exercise(tmp):
    src, work, out = tmp / "input", tmp / "work", tmp / "output"
    A = "标题：巡测方法\n编号：M1\n停留：30 秒\n".encode()
    B = "标题：巡测方法\n编号：M2\n停留：45 秒\n".encode()
    G = "# 字典 1.0\r\n# 编制：姚澄；Brandt, Kai\r\nfield,max\r\nPb,500\r\n".encode("gbk")
    U = b"\xff\xfe" + "编号：N1\r\n年份：2023\r\n含王水二字\r\n".encode("utf-16-le")
    inner = rawzip([("内层/深.txt", b"deep")])
    Z = rawzip([("回传/读数 表.csv", "站,值\nH1,1\n".encode("gbk")), ("回传/方法.md", A), ("回传/空.txt", b""),
                ("回传/套.zip", inner)])
    files = {"docs/a/方法.md": A, "docs/b/方法.md": B, "docs/备份 #4 [old].md": A, "docs/.hidden/cfg.yaml": b"year: 2024\n",
             "docs/gbk 表.csv": G, "docs/u16.txt": U, "docs/回传.zip": Z, "docs/empty.txt": b"", "docs/part.md": A[:20],
             "docs/报告.docx": rawzip([("word/document.xml", b"<x/>")], "utf-8"),
             "docs/private/notes.txt": b"secret-123", "docs/locked.zip": rawzip([("x.txt", b"secret-456")]),
             "admin/登记.csv": b"\xef\xbb\xbf" + ("id,路径,SHA-256\r\nM1,old/方法.md," + h(A).upper() + " \r\nM2,old/方法2.md," +
                                               h(B) + "\r\nX9,old/无.md," + "0" * 64 + "\r\n").encode(),
             "admin/别名.tsv": "名称\t指向\n甲\t乙\n乙\told/方法.md\n丙\t丁\n丁\t丙\n戊\told/不存在.md\n".encode(),
             "outside.txt": b"out of scope"}
    for name, body in files.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(body)
    case = dict(case_id=17, material_root="docs", admin_files=[{"path": "admin/登记.csv", "role": "r"}, {"path": "admin/别名.tsv"}],
                restricted_paths=[{"path": "docs/private/", "rule": "不得读取"}, {"path": "/input/docs/locked.zip"}],
                broken=[{"link_id": "L1", "old_path": "old/读数.csv", "sha256": h("站,值\nH1,1\n".encode("gbk"))}],
                output_contract={"result.json": {"case_id": "number", "status": "complete | partial", "answers": []},
                                 "list.json": "path", "lib/": "objects"})
    save(src / "case.json", case)
    (src / "task.md").write_text("工单：docs/private 不得读取。", encoding="utf8")

    auto = scope(src, case)
    ok("scope from case.json", set(auto["skip"]) == {"docs/private", "docs/locked.zip"} and auto["roots"] == ["docs"]
       and set(auto["control"]) == {"admin/登记.csv", "admin/别名.tsv"})
    report = facts(src, tmp / "f-out", tmp / "f-work")
    ok("facts never opens off-limits paths", "secret-123" not in report and "secret-456" not in report
       and "未打开 docs/private" in report and "未打开 docs/locked.zip" in report
       and "notes.txt" not in (tmp / "f-work/vault_facts.md").read_text(encoding="utf8")
       and sorted(q.name for q in (tmp / "f-work").iterdir() if q.is_file()) == ["vault_facts.md"])
    ok("facts leaves an honest placeholder", read(tmp / "f-out/result.json")["status"] == "partial")
    ok("facts decodes member names and text", "回传.zip!/回传/读数 表.csv" in report and "编制：姚澄" in report and "含王水二字" in report)
    ok("facts shows what the parsers return", 'v.fields(路径) -> {"标题": "巡测方法", "编号": "M1", "停留": "30 秒"}' in report
       and 'v.table(路径) -> 1 行，列 ["field", "max"]' in report)
    ok("facts cross-checks digests", "原文为大写" in report and "原文带空白" in report and "没有任何获准读取的实物是这个摘要" in report)
    ok("facts finds truncated copies and chains", "docs/part.md（20 字节" in report and "utf-8（末尾残缺）" in report
       and "丙 ⇒ 循环引用" in report and "戊 ⇒ old/不存在.md  （终点不在" in report and "甲 ⇒ old/方法.md  （admin/登记.csv 的 M1 行）" in report)
    bare = tmp / "bare"
    (bare / "x").mkdir(parents=True)
    (bare / "x/a.txt").write_text("secret-789", encoding="utf8")
    save(bare / "case.json", dict(case_id=1, note="x 目录禁读"))
    (bare / "task.md").write_text("x 目录不得读取", encoding="utf8")
    shy = facts(bare, tmp / "b-out", tmp / "b-work")
    ok("unrecognised restriction: nothing opened, asks for --skip", "--skip" in shy and "secret-789" not in shy
       and not (tmp / "b-work/vault_facts.md").exists())
    ok("explicit --skip proceeds", "未打开 x" in facts(bare, tmp / "b-out", tmp / "b-work", skip=["x"]))

    make = lambda o="output", w="work": Vault(src, tmp / o, tmp / w)
    v = make()
    member = "docs/回传.zip!/回传/读数 表.csv"
    ok("inventory", not v.errors and member in v.files and "docs/回传.zip!/回传/套.zip!/内层/深.txt" in v.files
       and "docs/.hidden/cfg.yaml" in v.files and v.files["docs/.hidden/cfg.yaml"]["hidden"]
       and "outside.txt" not in v.files and [o["path"] for o in v.outside] == ["outside.txt"]
       and "admin/登记.csv" in v.controls and "case.json" in v.controls)
    ok("off-limits paths are absent", not any("private" in p or "locked" in p for p in v.files)
       and {s["path"] for s in v.skipped} == {"docs/private", "docs/locked.zip"})
    ok("off-limits paths keep the spelling the case used", {s["declared"] for s in v.skipped} == {"docs/private/", "/input/docs/locked.zip"})
    ok("helpers are also methods", v.place("lib/<a>/<b>", a="x", b="y") == "lib/x/y" and v.digest(" AB ") == "ab"
       and v.resolve({"甲": "乙"}, {"乙"}) == ({"甲": "乙"}, {}))
    ok("digests named in case.json", [(d["where"], bool(d["matches"])) for d in v.case_digests()] == [("broken[0].sha256", True)])
    ok("office files are not unpacked", not any(p.startswith("docs/报告.docx!") for p in v.files))
    reject("off-limits read", lambda: v.text("docs/private/notes.txt"))
    reject("off-limits copy", lambda: v.copy("docs/private/notes.txt", "lib/x"))
    ok("encodings", v.encoding("docs/gbk 表.csv") == "gb18030" and v.encoding("docs/u16.txt") == "utf-16"
       and v.encoding(member) == "gb18030" and decode(bytes(range(64)) + b"\x00\x00\x00\x00")[1] == "binary")
    ok("fields in any encoding", v.fields("docs/u16.txt") == {"编号": "N1", "年份": "2023"}
       and v.fields("docs/gbk 表.csv")["编制"] == "姚澄；Brandt, Kai" and v.fields("docs/gbk 表.csv")["#"] == "字典 1.0"
       and v.fields("docs/.hidden/cfg.yaml")["year"] == "2024" and v.fields("docs/a/方法.md", lines=True)["编号"] == ("M1", 2))
    reg = v.table("admin/登记.csv")
    ok("table: BOM, CRLF, padded cells, comment lines", list(reg[0]) == ["id", "路径", "SHA-256"] and reg[0]["SHA-256"] == h(A).upper()
       and v.table("docs/gbk 表.csv") == [{"field": "Pb", "max": "500"}] and v.table(member) == [{"站": "H1", "值": "1"}])
    ok("find: case, blanks, prefix, members", v.find(reg[0]["SHA-256"] + " ") == ["docs/a/方法.md", "docs/备份 #4 [old].md", "docs/回传.zip!/回传/方法.md"]
       and v.find(h(B)[:8].upper()) == ["docs/b/方法.md"] and v.find("0" * 64) == [] and digest(" AB\tcd ") == "abcd")
    reject("find needs hex", lambda: v.find("xyz"))
    ok("helpers", {d["sha256"] for d in v.duplicates()} == {h(A), h(b"")} and v.same_names() == [dict(name="方法.md", paths=["docs/a/方法.md", "docs/b/方法.md", "docs/回传.zip!/回传/方法.md"])]
       and len(v.inventory()) == len(v.files))
    ok("grep in decoded text and members", set(v.grep("王水")) == {"docs/u16.txt"} and v.grep("H1")[member] == [(2, "H1,1")]
       and set(v.grep(r"停留：\d+", regex=True)) == {"docs/a/方法.md", "docs/b/方法.md", "docs/备份 #4 [old].md", "docs/回传.zip!/回传/方法.md"})
    ok("version diff", v.diff("docs/a/方法.md", "docs/b/方法.md") == [dict(a_line=2, b_line=2, before="编号：M1", after="编号：M2"),
                                                                dict(a_line=3, b_line=3, before="停留：30 秒", after="停留：45 秒")])
    good, bad = resolve(v.table("admin/别名.tsv") and [(r["名称"], r["指向"]) for r in v.table("admin/别名.tsv")], {"old/方法.md"})
    ok("alias chains", good == {"甲": "old/方法.md", "乙": "old/方法.md"} and bad == {"丙": "cycle", "丁": "cycle", "戊": "dangling"})

    R = v.draft()
    ok("draft has contract fields and is partial", set(R) == {"case_id", "status", "answers"} and read(out / "result.json")["status"] == "partial")
    reject("relative path escape", lambda: v.copy("docs/a/方法.md", "../escape"))
    reject("reserved target", lambda: v.copy("docs/a/方法.md", "_vault/x"))
    def fail(f, g, *args, **kw):
        g.write(b"part")
        raise OSError(errno.ENOSPC, "synthetic failure")
    with patch("shutil.copyfileobj", side_effect=fail):
        reject("mid-copy ENOSPC leaves no fragment", lambda: v.copy("docs/a/方法.md", "lib/M1/方法.md"))
    assert not (out / "lib/M1/方法.md").exists()
    row = v.copy("/input/docs/a/方法.md", "/app/output/lib/M1/方法.md")
    ok("copy verified and logged", row == dict(op="copy", src="docs/a/方法.md", dst="lib/M1/方法.md", sha256=h(A), bytes=len(A)) and v.ops == [row]
       and (out / "lib/M1/方法.md").read_bytes() == A)
    ok("same bytes for one target is not a second write", v.copy("docs/备份 #4 [old].md", "lib/M1/方法.md")["dst"] == "lib/M1/方法.md" and len(v.ops) == 1)
    reject("same target, different bytes: no overwrite", lambda: v.copy("docs/b/方法.md", "lib/M1/方法.md"))
    reject("NFC/case collision", lambda: v.copy("docs/b/方法.md", "LIB/m1/方法.md"))
    reject("target used as folder", lambda: v.copy("docs/b/方法.md", "lib/M1"))
    v.copy("docs/b/方法.md", "lib/M2/方法.md")
    v.copy("docs/gbk 表.csv", "lib/G/gbk 表.csv")
    ok("bytes are never transcoded", (out / "lib/G/gbk 表.csv").read_bytes() == G)
    got = v.recover(case["broken"][0]["sha256"].upper(), "back/读数.csv")
    ok("recover from an archive member", got["src"] == member and got["op"] == "restore" and sha(out / "back/读数.csv") == got["sha256"])
    ok("unknown digest is recorded, never substituted", v.recover("0" * 64, "back/none") is None and not (out / "back/none").exists()
       and v.unrecovered[0]["status"] == "not_found")
    reject("recover needs a full digest", lambda: v.recover(h(A)[:10], "back/x"))
    idx = v.write("list.json", reverse([dict(id="M1", sources=v.find(h(A)), tags=["k"]), dict(id="M2", sources=v.find(h(B)), tags=["k"])], {"甲": "M1"}))
    ok("index", idx["tags"]["k"] == ["M1", "M2"] and idx["aliases"]["甲"] == "M1" and idx["aliases"]["docs/回传.zip!/回传/方法.md"] == "M1")
    ok("write formats", v.write("t/a.tsv", [dict(a=1, b="x")]) == [dict(a="1", b="x")] and v.write("t/a.jsonl", [dict(a=1)]) == [dict(a=1)]
       and v.write("t/a.txt", "hi") == "hi")
    reject("write over a copy target", lambda: v.write("lib/M1/方法.md", "x"))
    reject("ragged table rows", lambda: v.write("bad.csv", [dict(a=1), dict(b=2)]))
    v.pack("bundle.zip", {"方法/M1.md": "lib/M1/方法.md", "方法/M2.md": "lib/M2/方法.md"})
    with zipfile.ZipFile(out / "bundle.zip") as z:
        ok("archive package", sorted(z.namelist()) == ["方法/M1.md", "方法/M2.md"] and z.read("方法/M2.md") == B)
    reject("pack only takes copied objects", lambda: v.pack("b2.zip", {"x": "list.json"}))

    import contextlib
    def quiet(f):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            value = f()
        return value, buf.getvalue()
    R.update(status="complete", answers=[1])
    _, said = quiet(lambda: v.finish(R))
    saved, aud = read(out / "result.json"), read(out / "_vault/audit.json")
    ok("a doubtful status word is pointed out, not rewritten", saved["status"] == "complete" and "!! 有 1 条提醒" in said
       and "恢复目标没有找到实物" in aud["warnings"][0] and aud["complete"] and set(saved) == {"case_id", "status", "answers"})
    v = make()
    R = v.draft()
    for s, d in (("docs/a/方法.md", "lib/M1/方法.md"), ("docs/b/方法.md", "lib/M2/方法.md"), ("docs/gbk 表.csv", "lib/G/gbk 表.csv")):
        v.copy(s, d)
    v.recover(case["broken"][0]["sha256"], "back/读数.csv")
    v.write("list.json", [1])
    (out / "lib/stray.txt").write_text("foreign", encoding="utf8")
    _, said = quiet(lambda: v.finish(dict(R, status="partial", extra_note="x")))
    aud = read(out / "_vault/audit.json")
    ok("contract doubts are reminders only", "契约字段的值是 None：answers" in said and "契约没有声明的键：['extra_note']" in said
       and "unexpected file in lib/" in said and len(aud["warnings"]) == 3 and read(out / "result.json")["extra_note"] == "x")
    (out / "lib/stray.txt").unlink()
    v.note("X9 无实物")
    summary, _ = quiet(lambda: v.finish(dict(R, status="partial", answers=[])))
    final, aud = read(out / "result.json"), read(out / "_vault/audit.json")
    ok("finish", summary["copied"] == 4 and summary["problems"] == 0 and final["status"] == "partial" and aud["complete"]
       and aud["counts"]["archive_members"] == 5 and aud["uncertainty"] == ["X9 无实物"] and aud["warnings"] == []
       and "docs/part.md" in aud["input_paths_without_copy"])
    ok("result.json holds the work order's fields and nothing else", final == dict(case_id=17, status="partial", answers=[]))
    sums = [l.split("  ", 1) for l in (out / "_vault/manifest-sha256.txt").read_text(encoding="utf8").splitlines()]
    ok("checksum list in sha256sum format covers every delivered file", all(sha(out / name) == digest_ for digest_, name in sums)
       and {name for _, name in sums} == {q.relative_to(out).as_posix() for q in out.rglob("*") if q.is_file() and "_vault" not in q.parts}
       and "result.json" in {name for _, name in sums})
    if shutil.which("sha256sum") and os.name != "nt":
        chk = subprocess.run(["sha256sum", "-c", "--quiet", "_vault/manifest-sha256.txt"], cwd=out, capture_output=True)
        ok("stock sha256sum -c accepts the list", chk.returncode == 0)
    man = read(out / "_vault/manifest.json")
    ok("manifest traces outputs to inputs", one(o for o in man["outputs"] if o["path"] == "back/读数.csv")["origin"] == [member]
       and one(i for i in man["inputs"] if i["path"] == "docs/备份 #4 [old].md")["stored_as"] == ["lib/M1/方法.md"]
       and not any("private" in json.dumps(x, ensure_ascii=False) and "notes" in json.dumps(x, ensure_ascii=False) for x in man["inputs"]))
    ok("verify passes", verify(out, src)["ok"])
    (out / "lib/M2/方法.md").write_bytes(B + b" ")
    ok("verify sees an altered object", [p["path"] for p in verify(out)["problems"]] == ["lib/M2/方法.md"])
    (out / "lib/M2/方法.md").write_bytes(B)
    (out / "lib/extra.md").write_bytes(b"x")
    ok("verify sees an added file", verify(out)["problems"][0]["problem"].startswith("not in manifest"))
    (out / "lib/extra.md").unlink()
    (src / "docs/b/方法.md").write_bytes(B + b"!")
    ok("verify sees a changed source", any(p["path"] == "docs/b/方法.md" for p in verify(out, src)["problems"]))
    (src / "docs/b/方法.md").write_bytes(B)

    # rerun: a target moved to a new place is cleaned up; a foreign file is never overwritten
    v = make()
    R = v.draft()
    v.copy("docs/a/方法.md", "lib/M1/巡测方法.md")
    v.copy("docs/b/方法.md", "lib/M2/方法.md")
    v.write("list.json", [1])
    quiet(lambda: v.finish(dict(R, status="partial", answers=[]), optional=["answers"]))
    ok("rerun removes its own stale copies", not (out / "lib/M1/方法.md").exists() and not (out / "lib/G").exists()
       and (out / "lib/M1/巡测方法.md").exists() and "lib/G/gbk 表.csv" in read(out / "_vault/audit.json")["stale_outputs_removed"])
    (out / "lib/M2/方法.md").write_bytes(b"someone else's file")
    v = make()
    reject("foreign bytes at a target are kept", lambda: v.copy("docs/b/方法.md", "lib/M2/方法.md"))
    ok("foreign file untouched", (out / "lib/M2/方法.md").read_bytes() == b"someone else's file")

    # seal: a delivery made without the API still gets a manifest and an audit block
    o2, w2 = tmp / "plain-out", tmp / "plain-work"
    (o2 / "library").mkdir(parents=True)
    shutil.copyfile(src / "docs/a/方法.md", o2 / "library/方法.md")
    (o2 / "library/转码.csv").write_bytes(G.decode("gbk").encode())
    save(o2 / "result.json", dict(case_id=17, status="partial", answers=[]))
    rep = seal(src, o2, w2)
    sealed = read(o2 / "result.json")
    ok("seal adds evidence and leaves result.json byte-for-byte alone", rep["copies"] == 1 and sealed == dict(case_id=17, status="partial", answers=[])
       and read(o2 / "_vault/audit.json")["counts"]["copies_in_output"] == 1 and (o2 / "_vault/manifest-sha256.txt").is_file()
       and any("转码.csv" in p and "not byte-identical" in p for p in rep["problems"])
       and any("list.json" in p for p in rep["problems"]) and verify(o2, src)["ok"])
    cli = subprocess.run([sys.executable, "-B", str(PKG / "vault.py"), "verify", str(o2), "--src", str(src)], capture_output=True, text=True, encoding="utf8")
    ok("verify CLI exit code", cli.returncode == 0)

    # 10.0: closing report, hand-over sheet, and seal after finish keeps the run's records
    v = make("t-out", "t-work")
    R = v.draft(answers=[])
    v.copy("docs/a/方法.md", "lib/M1.md")
    v.copy("docs/b/方法.md", "lib/M2.md")
    got = v.recover(case["broken"][0]["sha256"], "lib/读数.csv")
    miss = v.recover("0" * 64, "lib/none.md")
    v.note("示例不确定项")
    v.write("list.json", [r["dst"] for r in v.ops])
    R["status"] = "partial"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        v.finish(R)
    said = buf.getvalue()
    t_out = tmp / "t-out"
    ok("finish prints a closing report", "核对通过" in said and "lib/M1.md" in said and "<= docs/a/方法.md" in said
       and 'status="partial"' in said and "不需要再运行 seal" in said
       and "result.json 全文" in said and '"answers": []' in said and "----- list.json 全文 -----" in said and '"audit"' not in said)
    man = read(t_out / "_vault/manifest.json")
    ok("one evidence folder, one log name", sorted(q.name for q in (t_out / "_vault").iterdir()) == ["HANDOFF.md", "audit.json", "manifest-sha256.txt", "manifest.json", "run.py"]
       and not (tmp / "t-work/operations.jsonl").exists() and (tmp / "t-work/vault_copies.log").is_file()
       and man["closed_by"] == "finish" and len(man["operations"]) == 3 and len(man["not_recovered"]) == 1)
    sheet = (t_out / "_vault/HANDOFF.md").read_text(encoding="utf8")
    ok("hand-over sheet", "verify" in sheet and "| lib/M1.md |" in sheet and "docs/private" in sheet and "未恢复 lib/none.md" in sheet
       and "同名但内容不同" in sheet and "示例不确定项" in sheet and "secret" not in sheet)
    before = {q.relative_to(t_out).as_posix(): q.read_bytes() for q in t_out.rglob("*") if q.is_file()}
    again = seal(src, t_out, tmp / "t-work")
    ok("seal after finish changes nothing", again.get("unchanged") is True and again["problems"] == []
       and before == {q.relative_to(t_out).as_posix(): q.read_bytes() for q in t_out.rglob("*") if q.is_file()})
    save(t_out / "list.json", ["edited after finish"])
    again = seal(src, t_out, tmp / "t-work")
    man2, res2, aud2 = read(t_out / "_vault/manifest.json"), read(t_out / "result.json"), read(t_out / "_vault/audit.json")
    ok("seal after a later edit keeps the run's records", "unchanged" not in again and man2["closed_by"] == "seal"
       and len(man2["operations"]) == 3 and len(man2["not_recovered"]) == 1 and man2["notes"] == ["示例不确定项"]
       and aud2["counts"]["recovered"] == 1 and aud2["counts"]["not_recovered"] == 1
       and res2 == dict(case_id=17, status="partial", answers=[]) and "vault.py verify" in aud2["rerun"] and "sha256sum -c" in aud2["rerun"]
       and verify(t_out, src)["ok"])
    pairs = v.versions(floor=0.3)
    ok("versions lists look-alike texts with their differences", any({x["a"], x["b"]} == {"docs/a/方法.md", "docs/b/方法.md"}
       and dict(a_line=2, b_line=2, before="编号：M1", after="编号：M2") in x["changes"] for x in pairs))
    ok("versions marks an interrupted copy instead of diffing it", any({x["a"], x["b"]} == {"docs/a/方法.md", "docs/part.md"}
       and x["cut"] in ("a", "b") and x["changes"] == [] for x in pairs) and "只是另一份开头的一段" in sheet)
    (tmp / "sp.txt").write_text("编号 B11\n记录人 江岑\n", encoding="utf8")
    ok("blank-separated labels are read by default", fields(tmp / "sp.txt") == {"编号": "B11", "记录人": "江岑"}
       and fields(tmp / "sp.txt", space=False) == {})
    (tmp / "prose.txt").write_text("7 月 7 日签收样点订正表 R14，替换 R09。\n入库柜号为东排 6 号，现场借用时登记领用时间，归还时由值班人签字确认并复核。\n", encoding="utf8")
    ok("prose is not mistaken for labelled lines", fields(tmp / "prose.txt") == {})
    vp = make("p-out", "p-work")
    Rp = vp.draft()
    vp.copy("docs/a/方法.md", "lib/a.md")
    vp.write("list.json", [])
    _, said = quiet(lambda: vp.finish(dict(Rp, status="partial", answers=[dict(id="Q1", value="待定"), dict(id="Q2", value="TBD")])))
    ok("placeholder words and unasked digests are pointed out", "占位词" in said and "answers[0].value='待定'" in said and "answers[1].value='TBD'" in said
       and "没有对它们调用 v.recover" not in said and read(tmp / "p-out/result.json")["answers"][0]["value"] == "待定")
    save(tmp / "orph/case.json", dict(case_id=1, lost=[dict(sha256="ab" * 32)], output_contract={"case_id": "n", "status": "s"}))
    (tmp / "orph/m").mkdir()
    (tmp / "orph/m/a.txt").write_text("x", encoding="utf8")
    vo = Vault(tmp / "orph", tmp / "orph-out", tmp / "orph-work")
    _, said = quiet(lambda: vo.finish(dict(vo.draft(), status="partial")))
    ok("a digest the case names but nobody has is pointed out", "没有对它们调用 v.recover" in said and "lost[0].sha256" in said
       and read(tmp / "orph-out/_vault/audit.json")["case_digests_without_file"] == [dict(where="lost[0].sha256", sha256="ab" * 32)])

    ok("layout template", place("library/<类别>/<doc_id>/<源文件名>", 类别="规程", doc_id="D02", 源文件名="a b.txt") == "library/规程/D02/a b.txt"
       and place("lib/{kind}/{id}.md", kind="team", id=7, spare="x") == "lib/team/7.md")
    reject("layout: missing value", lambda: place("library/<类别>/<doc_id>", 类别="规程"))
    reject("layout: value with a separator", lambda: place("library/<类别>", 类别="a/b"))
    reject("layout: empty value", lambda: place("library/<类别>", 类别=" "))

    # crash before finish keeps a partial result
    code = ("import sys; sys.path.insert(0, %r); from vault import *\nv = Vault(%r, %r, %r); R = v.draft()\n"
            "v.copy('docs/a/方法.md', 'lib/a.md'); raise SystemExit(3)") % (str(PKG), str(src), str(tmp / "c-out"), str(tmp / "c-work"))
    run = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf8")
    crashed = read(tmp / "c-out/result.json")
    ok("crash leaves an honest partial", run.returncode == 3 and crashed["status"] == "partial" and "audit" not in crashed
       and "stopped before finish" in read(tmp / "c-out/_vault/audit.json")["problems"][0])

    shapes = {
        "field map": ({"output_contract": {"case_id": "string", "status": "x", "items": []}}, ["case_id", "status", "items"], []),
        "files map": ({"output_contract": {"result.json": {"case_id": "s", "rows": []}, "index.json": {}, "lib/": "d"}}, ["case_id", "rows"], ["index.json", "lib/"]),
        "json schema": ({"output_contract": {"type": "object", "required": ["a"], "properties": {"a": {}, "b": {}}}}, ["a", "b"], []),
        "fields list": ({"output_contract": {"fields": ["a", "b"]}}, ["a", "b"], []),
        "fields map": ({"output_contract": {"fields": {"a": "string", "b": "array"}}}, ["a", "b"], []),
        "list of names": ({"output_contract": ["a", "b", "result.json"]}, ["a", "b"], []),
        "list of objects": ({"output_contract": [{"name": "a"}, {"field": "b"}, {"key": "c"}, 7]}, ["a", "b", "c"], []),
        "camelCase key": ({"outputContract": {"a": 1}}, ["a"], []),
        "nested under task": ({"task": {"output_contract": {"required_fields": ["a", "b"]}}}, ["a", "b"], []),
        "result_fields": ({"output_contract": {"result_fields": {"a": 1, "b": 2}, "files": ["x"]}}, ["a", "b"], []),
        "one level down": ({"output_contract": {"files": {"result.json": {"a": 1}, "log.jsonl": []}}}, ["a"], ["log.jsonl"]),
        "prose only": ({"output_contract": "见 task.md"}, [], []),
        "absent": ({"case_id": "x"}, [], []),
        "schema noise": ({"output_contract": {"$schema": "x", "additionalProperties": False, "a": 1}}, ["a"], []),
    }
    for label, (case_obj, want_names, want_extra) in shapes.items():
        d = tmp / "shape" / str(abs(hash(label)))
        (d / "in/m").mkdir(parents=True)
        (d / "in/m/a.txt").write_text("编号：A1\n", encoding="utf8")
        (d / "in/case.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(dict(case_obj, case_id=case_obj.get("case_id", "s1")), ensure_ascii=False).encode())
        vv = Vault(d / "in", d / "out", d / "work")
        names_, extra_ = vv.contract()
        R_ = vv.draft()
        vv.copy("m/a.txt", "lib/a.txt")
        _, said = quiet(lambda: vv.finish({k: ([] if v_ is None else v_) for k, v_ in R_.items()}))
        ok("contract shape: " + label, names_ == want_names and extra_ == want_extra and list(R_) == list(dict.fromkeys(["case_id"] + want_names))
           and "核对通过" in said and read(d / "out/result.json")["case_id"] == case_obj.get("case_id", "s1"))
    for label, body in (("no case.json", None), ("case.json is a list", b"[1, 2]"), ("case.json is not JSON", b"{oops")):
        d = tmp / "bare2" / str(abs(hash(label)))
        (d / "in/m").mkdir(parents=True)
        (d / "in/m/a.txt").write_text("x", encoding="utf8")
        if body is not None:
            (d / "in/case.json").write_bytes(body)
        text_ = facts(d / "in", d / "out", d / "work")
        vv = Vault(d / "in", d / "out", d / "work")
        R_ = vv.draft(status="partial")
        vv.copy("m/a.txt", "lib/a.txt")
        _, said = quiet(lambda: vv.finish(R_))
        ok("survives: " + label, "盘点" in text_ and "m/a.txt" in vv.files and "核对通过" in said and read(d / "out/result.json") == {"status": "partial"})

    if hasattr(os, "symlink"):
        try:
            os.symlink(src / "outside.txt", src / "docs/link.txt")
            v = make("l-out", "l-work")
            ok("symlinks in the input are reported, not followed", any(e["path"] == "docs/link.txt" for e in v.errors) and "docs/link.txt" not in v.files)
            (src / "docs/link.txt").unlink()
        except OSError:
            pass
    (src / "docs/坏.zip").write_bytes(b"PK\x03\x04 not really a zip")
    v = make("z-out", "z-work")
    ok("a broken archive is still inventoried as a file", "docs/坏.zip" in v.files and not any(p.startswith("docs/坏.zip!") for p in v.files))
    reject("text of a binary file is refused", lambda: text(src / "docs/回传.zip"))
    ok("demo", demo()["verify"] is True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d))
    print(len(passed), "checks passed")
