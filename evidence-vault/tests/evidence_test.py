"""One-factor faults and valid controls. Run python3 tests/evidence_test.py [OTHER_SKILL] [--observe].
Only uses synthetic files, no evaluator or API. --observe prints outcomes without asserting improvements."""
import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
other = [p for p in sys.argv[1:] if not p.startswith("--")]
pkg = Path(other[0]).resolve() if other else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pkg))
from kb import KB, save, sha

checks = {}
def check(group, name, good):
    checks.setdefault(group, {})[name] = bool(good)

def cli(*cmd):
    return subprocess.run([sys.executable, "-B", *map(str, cmd)], capture_output=True, encoding="utf8", timeout=20)

def run(root):
    src, out, work = root / "input", root / "output", root / "work"
    old, new = "docs/old.md", "docs/new.md"
    for path, body in [(old, "限值 5 mm\n"), (new, "限值 15 mm\n检查间隔 2 h\n"),
                       ("docs/personal/a.txt", "EXCLUDE_ONE"), ("docs/extra/b.txt", "EXCLUDE_TWO")]:
        f = src / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf8")
    case = dict(case_id=81, material_root="docs", restricted_paths=["docs/personal"],
                questions=[dict(id="A", question="现行限值？"), dict(id="B", question="批准人？")],
                output_contract={"result.json": dict(case_id="int", status="partial", answers=[])})
    save(src / "case.json", case)
    x, y = sha(src / old), sha(src / new)
    def make():
        v = KB(src, out, work)
        v.register("M1", x, "superseded")
        v.register("M2", y)
        return v
    v = make()
    c = v.cite(new, "限值 15 mm")
    valid = dict(case_id=81, status="partial", answers=[
        dict(id="A", status="answered", value=15, claims=[dict(text="限值为 15 mm", citations=[c])],
             rejected=[v.reject(old, "限值 5 mm", "superseded")], missing=None),
        dict(id="B", status="insufficient", value=None, claims=[], rejected=[], missing="已查授权文本，缺批准人")])
    def detected(obj, v=None):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                report = (v or make()).finish(obj)
            return report["citation_warnings"] > 0
        except ValueError:
            return True
    def fault(label, change):
        data = copy.deepcopy(valid)
        a, b = data["answers"]
        change(data["answers"], a, b, a["claims"][0]["citations"][0])
        check("before", label, detected(data))
    fault("wrong text", lambda l,a,b,c: c.update(quote="限值 16 mm"))
    fault("wrong SHA", lambda l,a,b,c: c.update(sha256=x))
    fault("wrong integer line", lambda l,a,b,c: c.update(line=2))
    fault("wrong string line", lambda l,a,b,c: c.update(line="2"))
    fault("fractional line", lambda l,a,b,c: c.update(line=1.2))
    fault("wrong registered id", lambda l,a,b,c: c.update(doc_id="M1"))
    fault("claim without evidence", lambda l,a,b,c: a["claims"].append(dict(text="每小时一次", citations=[])))
    fault("number is a substring only", lambda l,a,b,c: a.update(value=5))
    fault("number only in rejected evidence", lambda l,a,b,c: (a.update(value=5), c.update(quote="限值")))
    fault("value despite no evidence", lambda l,a,b,c: b.update(value="Li"))
    fault("missing explanation", lambda l,a,b,c: b.update(missing=""))
    fault("question omitted", lambda l,a,b,c: l.pop())
    fault("question repeated", lambda l,a,b,c: l.append(b))
    fault("stale with reason in supporting claim", lambda l,a,b,c: c.update(path=old, line=1, sha256=x, doc_id="M1", quote="限值 5 mm", reason="source"))
    fault("restricted", lambda l,a,b,c: c.update(path="docs/personal/a.txt"))
    v = KB(src, out, work)
    v.register("M", x)
    v.register("M", y)
    try:
        v.cite(old, "限值 5 mm")
        refused = False
    except ValueError:
        refused = True
    check("before", "retired digest after correction", refused and v.doc_of(old) is None)
    check("controls", "valid current + rejected + insufficient", not detected(valid))
    historic = copy.deepcopy(valid)
    v = make()
    historic["answers"][0].update(value=5, claims=[dict(text="旧限值 5 mm", citations=[v.cite(old, "限值 5 mm", historical=True)])], rejected=[])
    # Same schema, but use an explicit question about the old document.
    v.case["questions"][0]["question"] = "旧版限值？"
    check("controls", "explicit historical", not detected(historic, v))
    for val in (15.0, {"limit":15,"period":2}):
        both = copy.deepcopy(valid)
        both["answers"][0].update(value=val)
        both["answers"][0]["claims"].append(dict(text="间隔 2 h", citations=[make().cite(new, "间隔 2 h")]))
        check("controls", "numeric " + str(val), not detected(both))
    v = make()
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        v.finish(valid)
    check("controls", "contract unchanged", json.loads((out / "result.json").read_text(encoding="utf8")) == valid)
    verify = lambda: cli(out / "_vault/verify.py", "--input", src).returncode
    check("controls", "standalone accepts unchanged delivery", verify() == 0)
    for name, file, change in [
        ("changed result only", "result.json", lambda r: r["answers"][0].update(value=8)),
        ("changed quote line", "_vault/citations.json", lambda r: r["citations"][0].update(line=2)),
        ("dropped citation", "_vault/citations.json", lambda r: r["citations"].pop()),
        ("wrong question binding", "_vault/citations.json", lambda r: r["citations"][0].update(item="B")),
        ("changed registry", "_vault/citations.json", lambda r: r["registry"]["M2"].update(status="superseded"))]:
        f = out / file
        raw = f.read_bytes()
        data = json.loads(raw)
        change(data)
        save(f, data)
        check("after", name, verify() == 1)
        f.write_bytes(raw)
    # A manual exclusion should add to, not replace, the declared ones, and survive a second process.
    init = cli(pkg / "kb.py", "init", "--src", src, "--out", out, "--work", work, "--skip", "docs/extra")
    check("scope", "manual + declared", init.returncode == 0 and "限值 15" in init.stdout and "EXCLUDE_" not in init.stdout)
    check("scope", "manual preserved", not KB(src, out, work).search("EXCLUDE_"))
    case["output_contract"] = {"required_outputs":{"result.json":"see result_fields","index.json":"index"},
                               "result_fields":{"case_id":"id","status":"s","answers":[]}}
    save(src / "case.json", case)
    keys, extra = make().contract()
    check("schema", "separate field definitions", keys == ["case_id","status","answers"] and extra == ["index.json"])

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        run(Path(d))
    for group, results in checks.items():
        print(group, sum(results.values()), "/", len(results), "missed:", [k for k,v in results.items() if not v])
    if "--observe" not in sys.argv:
        assert all(all(x.values()) for x in checks.values())
    print(sum(map(len, checks.values())), "observations")
