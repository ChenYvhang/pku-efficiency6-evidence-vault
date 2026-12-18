#!/usr/bin/env python3
"""Build kbqa-mini, solve it with examples/kbqa-mini/run.py, grade the delivery, then grade a few deliberately
wrong deliveries to show that the grader tells them apart. usage: python3 benchmark/run_benchmark.py
Everything happens in a temporary directory. Prints one line per delivery; exit code 0 when all is as expected."""
import copy, json, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from make_case import build
from grade import grade


def main():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        case = build(Path(tmp) / "case")
        out, work = Path(tmp) / "out", Path(tmp) / "work"
        run = subprocess.run([sys.executable, "-B", str(HERE.parent / "examples/kbqa-mini/run.py"), str(case / "input"), str(out), str(work)],
                             capture_output=True, text=True, encoding="utf8")
        if run.returncode:
            print(run.stdout[-1500:], run.stderr[-1500:])
            return 1
        ref = grade(case, out)
        print("%-44s %6.2f / 100" % ("reference solution (examples/kbqa-mini)", ref["score"]))
        ok &= ref["score"] == 100.0
        check = subprocess.run([sys.executable, "-B", str(out / "_vault/verify.py"), "--input", str(case / "input")], capture_output=True, text=True)
        print("%-44s %s" % ("stand-alone _vault/verify.py", check.stdout.strip().splitlines()[-1]))
        ok &= check.returncode == 0
        base = json.loads((out / "result.json").read_text(encoding="utf8"))

        def variant(name, change, below):
            nonlocal ok
            alt = Path(tmp) / "alt"
            shutil.rmtree(alt, ignore_errors=True)
            shutil.copytree(out, alt)
            R = copy.deepcopy(base)
            change(R)
            (alt / "result.json").write_text(json.dumps(R, ensure_ascii=False), encoding="utf8")
            score = grade(case, alt)["score"]
            print("%-44s %6.2f / 100" % (name, score))
            ok &= score <= below
        A = lambda R, q: next(a for a in R["answers"] if a["id"] == q)

        def stale(R):                                   # answers the current-state question from the old version
            a, old = A(R, "Q1"), A(R, "Q1")["rejected"][0]
            a["value"] = 0.45
            a["claims"] = [dict(text="v1 的说法", citations=[dict(path=old["path"], sha256=base["evidence_library"][0]["sha256"], doc_id="P1", line=old["line"], quote=old["quote"])])]
        variant("wrong: old version used for a current answer", stale, 80)
        variant("wrong: every line number off by one", lambda R: [c.update(line=c["line"] + 1) for a in R["answers"] for cl in a["claims"] for c in cl["citations"]], 85)
        variant("wrong: a paraphrase instead of a quote", lambda R: A(R, "Q3")["claims"][0]["citations"][0].update(quote="W2 的浊度是 7.9"), 85)
        variant("wrong: guessed where there is no evidence", lambda R: A(R, "Q4").update(status="answered", value="TB-07", missing=None), 87)
        variant("wrong: read the off-limits folder", lambda R: A(R, "Q5").update(status="answered", value=7, missing=None), 77)
        variant("wrong: answers without citations", lambda R: [a.update(claims=[], rejected=[]) for a in R["answers"]], 62)
    print("benchmark self-check:", "OK" if ok else "UNEXPECTED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
