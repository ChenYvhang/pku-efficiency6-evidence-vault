"""evidence-vault 2.0 — question answering over a research file library with citations that can be re-checked.

Built on vault.py (inventory, archive members, encodings, verified copies). This module adds:
  KB.cite(path, text)      a citation located by the tool: {path, sha256, doc_id, line, quote}
  KB.reject(path, text, r) evidence that was read but not used, with the reason
  KB.search(*terms)        line hits over every readable text, copies collapsed, each search recorded
  KB.absent(*terms)        a recorded negative search: what was looked for, where, and what could not be read
  KB.finish(result)        checks every citation in the result against the source line, then writes the evidence pack
CLI:
  python3 kb.py init [--skip P..] [--page N]   all facts: inventory, digests, versions clues, numbered text
  python3 kb.py search WORD [WORD..]           ad-hoc line search (recorded)
  python3 kb.py verify [OUTPUT_DIR]            re-check a delivery (same as the copy left in _vault/verify.py)
Python 3.9+, standard library only.
"""
import builtins
import csv
import difflib
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vault as _engine
from vault import *                                    # noqa: F401,F403  (Vault helpers stay available to run.py)
from vault import SEP, Vault, _atomic, _json, _scope, decode, digest, facts, need, save, sha

KB_VERSION = "2.0"
PATH_KEYS = ("path", "file", "file_path", "source_path", "source_file")
QUOTE_KEYS = ("quote", "verbatim_quote", "原文", "excerpt")
LINE_KEYS = ("line", "line_no", "line_number", "line_start")
ID_KEYS = ("id", "question_id", "qid", "doc_id", "link_id")


def _squash(s):
    return " ".join(str(s).split())


def _tokens(s):
    s = str(s).lower()
    out = re.findall(r"[a-z0-9][a-z0-9_.\-]*", s)
    for run in re.findall(r"[㐀-鿿]+", s):
        out += [run[i:i + 2] for i in range(max(1, len(run) - 1))]
    return out


class KB(Vault):
    """A Vault that also keeps track of evidence: who is registered, what was cited, what was searched."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.registry, self._by_sha, self._allowed = {}, {}, {}
        self.citations, self.rejected, self.searches = [], [], []
        self._linecache, self._hist = {}, set()

    # ----- reading by line -----

    def lines(self, path):
        """Decoded lines of an inventoried file or archive member; line numbers start at 1 (index + 1)."""
        path = self._in(path)
        h = (self.files.get(path) or self.controls[path])["sha256"]
        if h not in self._linecache:
            body = decode(self.blob(path))[0]
            need(body is not None, f"读不出文字（二进制或未知编码），不能引用：{path}")
            self._linecache[h] = body.splitlines()
        return self._linecache[h]

    def _sha(self, path):
        return (self.files.get(path) or self.controls[path])["sha256"]

    # ----- who may be cited -----

    def register(self, doc_id, checksum, status="current", **more):
        """Declare one registered item: its id, its effective SHA-256 (after corrections) and its version status
        as the administrative record gives it. Returns the input paths that hold exactly these bytes ([] if none)."""
        h = digest(checksum)
        need(re.fullmatch(r"[0-9a-f]{64}", h), f"register 需要完整的 SHA-256：{checksum!r}")
        paths = self.find(h)
        self.registry[str(doc_id)] = dict(sha256=h, status=str(status), paths=paths, **more)
        self._by_sha[h] = str(doc_id)
        return paths

    def allow(self, path, label=None):
        """Make one more file citable (for example a file recovered by digest). label goes into doc_id."""
        path = self._in(path)
        self._allowed[self._sha(path)] = label
        return path

    def doc_of(self, path):
        """Registered id of the item whose bytes this path holds, or None."""
        return self._by_sha.get(self._sha(self._in(path)))

    # ----- citations -----

    def _locate(self, path, text, line=None):
        lines = self.lines(path)
        want = _squash(text)
        need(len(want) >= 2, "quote 太短")
        hits = [n for n, s in enumerate(lines, 1) if want in _squash(s)]
        if not hits:
            near = difflib.get_close_matches(want, [_squash(s) for s in lines if s.strip()], n=1, cutoff=0.3)
            where = next((n for n, s in enumerate(lines, 1) if near and _squash(s) == near[0]), None)
            hint = f"最接近的是第 {where} 行：{near[0][:120]!r}" if near else "这个文件里没有相近的行"
            whole = want in _squash(" ".join(lines))
            raise ValueError(f"{path} 里没有哪一行包含 {text[:60]!r}" + ("（它跨了两行，请只引其中一行）。" if whole else "。") + hint)
        if line is not None:
            need(int(line) in hits, f"{path}：{text[:40]!r} 在第 {hits} 行，不在第 {line} 行")
            hits = [int(line)]
        need(len(hits) == 1, f"{path}：{text[:40]!r} 出现在第 {hits} 行，请多引几个字，或用 line= 指明")
        n = hits[0]
        quote = text if text in lines[n - 1] else lines[n - 1].strip()
        return n, quote

    def cite(self, path, text, *, line=None, historical=False):
        """A citation the tool has located: {path, sha256, doc_id, line, quote}. text must be literal text from
        one line of the file (any encoding, archive members included). Refused when the file is not something
        that may be cited: after register() has been called, only administrative files, files whose bytes match
        a registered item, and files passed to allow(). A registered item whose status is not "current" needs
        historical=True (use it only when the question asks about that version)."""
        path = self._in(path)
        n, quote = self._locate(path, text, line)
        h = self._sha(path)
        doc = None
        if path in self.controls:
            pass
        elif h in self._by_sha:
            doc = self._by_sha[h]
            status = self.registry[doc]["status"]
            need(historical or status == "current",
                 f"{path} 是 {doc}，版本状态 {status}，不是现行版。问题问的若是现行情况，改引现行版本；"
                 f"问的就是这个版本才加 historical=True；只是想说明没采用它，用 v.reject(...)")
        elif h in self._allowed:
            doc = self._allowed[h]
        else:
            need(not self.registry,
                 f"{path}（{h[:12]}）与任何登记条目的摘要都不吻合，不能当证据。想说明没采用它，用 v.reject(路径, 原文, 原因)；"
                 "它确实可以引用（例如按摘要恢复的文件）时先 v.allow(路径, 标签)")
        row = dict(path=path, sha256=h, doc_id=doc, line=n, quote=quote)
        if historical:
            self._hist.add((path, n))
        self.citations.append(dict(row, status=self.registry[doc]["status"] if doc in self.registry else None))
        return dict(row)

    def reject(self, path, text, reason, *, line=None):
        """Evidence that was read and deliberately not used: {path, line, quote, reason}. Any readable file."""
        path = self._in(path)
        n, quote = self._locate(path, text, line)
        row = dict(path=path, line=n, quote=quote, reason=str(reason))
        self.rejected.append(dict(row, sha256=self._sha(path), doc_id=self._by_sha.get(self._sha(path))))
        return dict(row)

    # ----- searching -----

    def search(self, *terms, any=False, limit=40):
        """Lines that contain every term (any=True: at least one), over all readable material and administrative
        files, one hit per distinct content. -> [{path, line, text, sha256, doc_id, status, copies}]. Recorded."""
        need(terms and all(isinstance(t, str) and t for t in terms), "search 需要至少一个词")
        low = [t.lower() for t in terms]
        hits, seen, scanned, unreadable = [], set(), 0, []
        for p in [*self.controls, *self.files]:
            if p in ("case.json", "task.md"):
                continue
            h = self._sha(p)
            if h in seen:
                continue
            seen.add(h)
            try:
                lines = self.lines(p)
            except ValueError:
                if (self.files.get(p) or self.controls[p])["bytes"]:
                    unreadable.append(p)
                continue
            scanned += 1
            for n, s in enumerate(lines, 1):
                t = s.lower()
                ok = [w in t for w in low]
                if (builtins.any(ok) if any else all(ok)):
                    doc = self._by_sha.get(h)
                    hits.append(dict(path=p, line=n, text=s.strip(), sha256=h, doc_id=doc,
                                     status=self.registry[doc]["status"] if doc else None,
                                     copies=len(self.groups.get(h, [])) or 1))
        self.searches.append(dict(terms=list(terms), mode="any" if any else "all", texts_searched=scanned, hits=len(hits),
                                  unreadable=unreadable, not_opened=[s["path"] for s in self.skipped]))
        return hits[:limit]

    def absent(self, *terms):
        """Say that something is not in the library, with the search that shows it. Runs search(any=True) and
        returns one sentence naming the terms, how many texts were searched, the hits (if any), the files that
        could not be read and the paths that were not opened. Put it in the answer's `missing` field."""
        hits = self.search(*terms, any=True)
        last = self.searches[-1]
        s = f"在授权范围内的 {last['texts_searched']} 份文本（含压缩包成员和管理依据）里检索「{'」「'.join(terms)}」"
        s += f"：{last['hits']} 处命中" + ("" if hits else "，没有任何一行提到")
        if hits:
            s += "（" + "；".join(f"{h['path'].rsplit('/', 1)[-1]} 第 {h['line']} 行" for h in hits[:4]) + ("…" if len(hits) > 4 else "") + "），都不构成答案"
        if last["unreadable"]:
            s += f"；读不出文字的文件 {len(last['unreadable'])} 个（{'、'.join(p.rsplit('/', 1)[-1] for p in last['unreadable'][:4])}）"
        if last["not_opened"]:
            s += f"；禁读路径未检索：{'、'.join(last['not_opened'])}"
        return s + "。"

    # ----- closing -----

    def _walk_citations(self, obj, where="", owner=None):
        """Every dict in the result that carries a path and a quote: (json path, dict, id of the enclosing item)."""
        if isinstance(obj, dict):
            mine = next((str(obj[k]) for k in ID_KEYS if isinstance(obj.get(k), (str, int))), None) or owner
            pk = next((k for k in PATH_KEYS if isinstance(obj.get(k), str)), None)
            qk = next((k for k in QUOTE_KEYS if isinstance(obj.get(k), str)), None)
            if pk and qk:
                yield where, obj, owner, pk, qk
            for k, x in obj.items():
                yield from self._walk_citations(x, f"{where}.{k}" if where else str(k), mine)
        elif isinstance(obj, list):
            for n, x in enumerate(obj):
                yield from self._walk_citations(x, f"{where}[{n}]", owner)

    def check_citations(self, result):
        """Re-check every citation-shaped object in the result against the source. -> (rows, problems, warnings)."""
        rows, bad, warn = [], [], []
        for where, c, owner, pk, qk in self._walk_citations(result):
            raw_path = c[pk]
            path = _scope(raw_path)
            if any(path == s["path"] or path.startswith(s["path"].rstrip("/") + "/") or path.startswith(s["path"] + "!") for s in self.skipped):
                bad.append(f"{where}：引用了禁读路径 {raw_path}，必须删掉")
                continue
            if path not in self.files and path not in self.controls:
                bad.append(f"{where}：{raw_path} 不在授权盘点里（路径要与 init 列出的完全一致，压缩包成员写作 <包>{SEP}<成员>）")
                continue
            line = next((c[k] for k in LINE_KEYS if k in c and c[k] is not None), None)
            try:
                n, quote = self._locate(path, c[qk], int(line) if isinstance(line, (int, float)) and not isinstance(line, bool) else None)
            except ValueError as e:
                bad.append(f"{where}：{e}")
                continue
            h = self._sha(path)
            given = c.get("sha256")
            if isinstance(given, str) and digest(given) != h:
                bad.append(f"{where}：sha256 与 {path} 的实际摘要不符，应为 {h}")
                continue
            role = "rejected" if "reason" in c else "support"
            doc = self._by_sha.get(h) or self._allowed.get(h)
            status = self.registry[doc]["status"] if doc in self.registry else None
            if role == "support" and self.registry and path not in self.controls:
                if h not in self._by_sha and h not in self._allowed:
                    warn.append(f"{where}：{path} 与任何登记条目的摘要都不吻合，却被当作证据")
                elif status not in (None, "current") and not c.get("historical") and (path, n) not in self._hist:
                    warn.append(f"{where}：引用的 {doc} 版本状态是 {status}；问的若是现行情况，应改引现行版本")
            rows.append(dict(where=where, item=owner, role=role, path=path, line=n, quote=quote, sha256=h, doc_id=doc,
                             version_status=status, reason=c.get("reason"), encoding=self.encoding(path),
                             locator=self._locator(path)))
        return rows, bad, warn

    def _locator(self, path):
        """How to reach the bytes without this tool: a file under the input root, then member indexes if archived."""
        chain = []
        while path in self._members:
            path, idx = self._members[path]
            chain.insert(0, idx)
        return dict(file=path, members=chain)

    def inventory6(self):
        """One row per input path with the six things a reviewer asks about: type, metadata, directory level,
        duplicates, version, access and source."""
        group = {h: n for n, h in enumerate((h for h, ps in self.groups.items() if len(ps) > 1), 1)}
        clash = {p for x in self.same_names() for p in x["paths"]}
        rows = []
        for p, r in self.files.items():
            name = p.split(SEP)[-1]
            doc = self._by_sha.get(r["sha256"])
            try:
                enc = self.encoding(p) if r["bytes"] else "empty"
            except Exception:
                enc = "unknown"
            rows.append(dict(
                path=p, file_type=PurePosixPath(name).suffix.lower() or "(none)", encoding=enc, bytes=r["bytes"], sha256=r["sha256"],
                directory_depth=r["depth"], top_directory=p.split("/")[0] if "/" in p else ".",
                duplicate_group=f"G{group[r['sha256']]}" if r["sha256"] in group else "",
                same_name_other_content="yes" if p in clash else "",
                registered_as=doc or "", version_status=self.registry[doc]["status"] if doc else "",
                access="read", permissions=r.get("mode") or "", source="archive member of " + r["zip"] if r["zip"] else "file",
                hidden="yes" if r["hidden"] else ""))
        for p, r in self.controls.items():
            rows.append(dict(path=p, file_type=PurePosixPath(p).suffix.lower() or "(none)", encoding=self.encoding(p), bytes=r["bytes"],
                             sha256=r["sha256"], directory_depth=r["depth"], top_directory=p.split("/")[0] if "/" in p else ".",
                             duplicate_group="", same_name_other_content="", registered_as="", version_status="",
                             access="read", permissions=r.get("mode") or "", source="administrative record", hidden=""))
        for s in self.skipped:
            rows.append(dict(path=s["path"], file_type="", encoding="", bytes="", sha256="", directory_depth=s["path"].count("/") + 1,
                             top_directory=s["path"].split("/")[0], duplicate_group="", same_name_other_content="", registered_as="",
                             version_status="", access="not opened: " + s["reason"], permissions="", source="restricted", hidden=""))
        for e in self.errors:
            rows.append(dict(path=e["path"], file_type="", encoding="", bytes="", sha256="", directory_depth=e["path"].count("/") + 1,
                             top_directory=e["path"].split("/")[0], duplicate_group="", same_name_other_content="", registered_as="",
                             version_status="", access="read error: " + e["reason"], permissions="", source="", hidden=""))
        return rows

    def finish(self, result, *, optional=()):
        """Check every citation in the result against its source line, then close the delivery as Vault.finish
        does and add the evidence pack under _vault/: citations.json and .csv, inventory.csv (six dimensions),
        qa_report.md, searches.jsonl and verify.py (a stand-alone re-check that needs nothing but Python)."""
        result = json.loads(_json(result))
        rows, bad, warn = self.check_citations(result)
        need(not bad, "引用没有通过核对，result.json 尚未更新。逐条修正后重跑：\n- " + "\n- ".join(bad))
        summary = super().finish(result, optional=optional)
        pack = self.out / "_vault"
        save(pack / "citations.json", dict(tool=f"evidence-vault {KB_VERSION}", case_id=self.case.get("case_id"),
                                           registry=self.registry, citations=rows, searches=self.searches))
        buf = io.StringIO(newline="")
        cols = ["item", "role", "path", "line", "quote", "sha256", "doc_id", "version_status", "reason", "where"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        _atomic(pack / "citations.csv", buf.getvalue().encode())
        inv = self.inventory6()
        buf = io.StringIO(newline="")
        w = csv.DictWriter(buf, fieldnames=list(inv[0]) if inv else ["path"], lineterminator="\n")
        w.writeheader()
        w.writerows(inv)
        _atomic(pack / "inventory.csv", buf.getvalue().encode())
        _atomic(pack / "searches.jsonl", "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in self.searches).encode())
        _atomic(pack / "qa_report.md", self._qa_report(result, rows, warn).encode())
        _atomic(pack / "verify.py", VERIFY_PY.encode())
        support = sum(r["role"] == "support" for r in rows)
        print(f"引用核对：result.json 里 {len(rows)} 处引用（支持 {support}，未采用 {len(rows) - support}）全部对回了原文的那一行，"
              f"摘要与文件一致。检索记录 {len(self.searches)} 次。")
        for x in warn:
            print("  提醒：" + x)
        print("证据包在 _vault/：citations.csv（引用矩阵）、inventory.csv（文件类型、元数据、目录层级、重复、版本、权限与来源）、"
              "qa_report.md（逐题答案与引用）、verify.py（独立复核：python3 _vault/verify.py --input /input）。")
        print("最后一步：用一条回复交代结果——逐题给出答案和引用位置（文件 + 行号）、没有依据或受限的题缺什么、"
              "版本与重复的处理、未完成的事项、/app/output 里的文件清单。")
        return dict(summary, citations=len(rows), citation_warnings=len(warn))

    def _qa_report(self, result, rows, warn):
        by_item = {}
        for r in rows:
            by_item.setdefault(r["item"], []).append(r)
        L = [f"# 问答与引用报告（evidence-vault {KB_VERSION} 自动生成）", "",
             f"- 案例：{self.case.get('case_id')}；result.json 自报状态：{result.get('status')}",
             f"- 引用 {len(rows)} 处，全部在所写文件的所写行逐字找到；涉及 {len({r['path'] for r in rows})} 个文件",
             f"- 登记条目 {len(self.registry)} 个；记录在案的检索 {len(self.searches)} 次", ""]
        asked = {str(q.get("id")): q.get("question") for q in self.case.get("questions", []) if isinstance(q, dict)}
        answers = next((v for v in result.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
                        and any(str(x.get("id", x.get("question_id"))) in asked for x in v)), [])
        if answers:
            L += ["## 逐题", ""]
        for a in answers:
            qid = str(a.get("id", a.get("question_id")))
            L.append(f"### {qid}　{asked.get(qid, '')}")
            for k in ("status", "value", "answer", "missing", "note"):
                if k in a and a[k] not in (None, "", []):
                    L.append(f"- {k}：{json.dumps(a[k], ensure_ascii=False) if not isinstance(a[k], str) else a[k]}")
            for r in by_item.get(qid, []):
                tag = "引用" if r["role"] == "support" else f"未采用（{r['reason']}）"
                doc = f"{r['doc_id']}，{r['version_status']}" if r["doc_id"] and r["version_status"] else (r["doc_id"] or "管理依据或未登记")
                L.append(f"- {tag}：`{r['path']}` 第 {r['line']} 行 [{doc}]：「{r['quote']}」")
            L.append("")
        rest = [r for r in rows if r["item"] not in {str(a.get("id", a.get("question_id"))) for a in answers}]
        if rest:
            L += ["## 其他引用", ""] + [f"- {r['where']}：`{r['path']}` 第 {r['line']} 行：「{r['quote']}」" for r in rest] + [""]
        if self.registry:
            L += ["## 登记条目与可引用的实物", "", "| 条目 | 版本状态 | SHA-256 前 12 位 | 授权范围内的实物 |", "|---|---|---|---|"]
            L += [f"| {d} | {r['status']} | {r['sha256'][:12]} | {'；'.join(r['paths']) or '没有'} |" for d, r in self.registry.items()]
            L.append("")
        if self.searches:
            L += ["## 检索记录", ""]
            L += [f"- {'、'.join(s['terms'])}（{s['mode']}）：检索 {s['texts_searched']} 份文本，{s['hits']} 处命中" for s in self.searches]
            L.append("")
        if warn:
            L += ["## 提醒", ""] + [f"- {x}" for x in warn] + [""]
        L += ["## 怎么复核", "", "```", "python3 _vault/verify.py --input <输入目录>", "```", "",
              "逐条打开引用的文件（压缩包成员按序号取出），按记录的编码解码，核对摘要和该行原文。退出码 0 表示全部一致。"]
        return "\n".join(L) + "\n"



VERIFY_PY = r'''#!/usr/bin/env python3
"""Stand-alone re-check of a delivery made with evidence-vault. Needs only Python 3.
usage: python3 verify.py [--input /input]     (run from anywhere; reads the files next to this script)
For every citation in citations.json: open the cited file (archive members by index), compare its SHA-256,
decode it as recorded and look for the quote on the recorded line. For every delivered file in
manifest.json: compare its SHA-256. Prints one line per problem and a summary; exit code 0 = all good."""
import argparse, hashlib, io, json, sys, zipfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--input", default="/input")
args = ap.parse_args()
root, out = Path(args.input), HERE.parent
squash = lambda s: " ".join(str(s).split())

def blob(loc):
    data = (root / loc["file"]).read_bytes()
    for idx in loc["members"]:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read(z.infolist()[idx])
    return data

bad, n = [], 0
cites = json.loads((HERE / "citations.json").read_text(encoding="utf-8"))["citations"]
for c in cites:
    n += 1
    try:
        raw = blob(c["locator"])
    except Exception as e:
        bad.append("%s: cannot open (%s)" % (c["path"], e)); continue
    if hashlib.sha256(raw).hexdigest() != c["sha256"]:
        bad.append("%s: SHA-256 differs from the citation" % c["path"]); continue
    enc = c["encoding"]
    text = raw.decode(enc.split("（")[0], errors="ignore" if "（" in enc else "strict")
    lines = text.splitlines()
    if not (1 <= c["line"] <= len(lines)) or squash(c["quote"]) not in squash(lines[c["line"] - 1]):
        bad.append("%s line %s: quote not found there" % (c["path"], c["line"]))
m, files = HERE / "manifest.json", 0
if m.is_file():
    for o in json.loads(m.read_text(encoding="utf-8"))["outputs"]:
        f = out / o["path"]
        files += 1
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != o["sha256"]:
            bad.append("%s: delivered file missing or changed" % o["path"])
for b in bad:
    print("PROBLEM", b)
print("checked %d citations and %d delivered files: %s" % (n, files, "all good" if not bad else "%d problem(s)" % len(bad)))
sys.exit(1 if bad else 0)
'''


# ---------- command line ----------

def main(argv=None):
    import argparse
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=["init", "search", "verify", "facts", "seal", "demo"])
    a.add_argument("words", nargs="*")
    a.add_argument("--src", default="/input")
    a.add_argument("--out", default="/app/output")
    a.add_argument("--work", default="/app/work")
    a.add_argument("--skip", nargs="*")
    a.add_argument("--page", type=int, default=1)
    ns = a.parse_args(argv)
    if ns.command in ("init", "facts"):
        # a larger preview budget than the engine's default: answering needs the whole text of short files, with line numbers
        page = facts(ns.src, ns.out, ns.work, skip=ns.skip, page=ns.page, budget=90000)
        page = page.replace("【archive-vault facts】", "【evidence-vault init】").replace("vault.py facts", "kb.py init")
        print(page)
        return 0
    if ns.command == "search":
        v = KB(ns.src, ns.out, ns.work, skip=ns.skip)
        hits = v.search(*ns.words, any=False)
        for h in hits:
            print(f"{h['path']}:{h['line']}  [{h['sha256'][:12]}，{h['copies']} 份]  {h['text'][:160]}")
        s = v.searches[-1]
        print(f"—— 检索 {s['texts_searched']} 份文本，{s['hits']} 处命中；读不出文字 {len(s['unreadable'])} 个；禁读未检索 {len(s['not_opened'])} 处")
        with (Path(ns.work) / "kb_searches.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
        return 0
    if ns.command == "verify":
        import subprocess
        target = Path(ns.words[0] if ns.words else ns.out) / "_vault/verify.py"
        need(target.is_file(), f"没有找到 {target}")
        return subprocess.call([sys.executable, "-B", str(target), "--input", ns.src])
    return _engine.main([ns.command, *ns.words, "--src", ns.src, "--out", ns.out, "--work", ns.work])


if __name__ == "__main__":
    sys.exit(main())
