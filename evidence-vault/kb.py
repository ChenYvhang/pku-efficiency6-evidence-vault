"""evidence-vault 13 — question answering over a research file library with citations that can be re-checked.

Built on vault.py (inventory, archive members, encodings, verified copies). This module adds:
  KB.cite(path, text)      a citation located by the tool: {path, sha256, doc_id, line, quote}
  KB.reject(path, text, r) evidence that was read but not used, with the reason
  KB.search(*terms)        line hits over every readable text, copies collapsed, each search recorded
  KB.absent(*terms)        a recorded negative search: what was looked for, where, and what could not be read
  KB.finish(result)        checks every citation in the result against the source line, then writes the evidence pack
CLI:
  python3 kb.py init [--skip P..] [--page N] [--full]   work order and numbered sources, long files ranked by query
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
import shlex
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import NamedTuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vault as _engine
import calctrace as _calc
import metrology as _units
import decisions as _rules
import records as _records
import replicate as _replay
import formats as _formats
from vault import *                                    # noqa: F401,F403  (Vault helpers stay available to run.py)
from vault import SEP, Vault, _atomic, _json, _scope, decode, digest, facts, need, save, sha

KB_VERSION = "14.0"
PATH_KEYS = ("path", "file", "file_path", "source_path", "source_file")
QUOTE_KEYS = ("quote", "verbatim_quote", "原文", "excerpt")
LINE_KEYS = ("line", "line_no", "line_number", "line_start")
ID_KEYS = ("question_id", "qid", "id")


def _squash(s):
    return " ".join(str(s).split())


def _match(s):
    return "".join(unicodedata.normalize("NFKC",s).casefold().split())


def _id(obj):
    return next((str(obj[k]) for k in ID_KEYS if isinstance(obj.get(k), (str, int))), None)


def _brief(value, size):
    s = _squash(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    return s if len(s) <= size else s[:size-1] + "…"


def _bounds(src, work, skip, casefile=None):
    """Apply user exclusions additively. Bind persisted choices to this case and task only."""
    root = Path(src).resolve()
    task = root / "task.md"
    meta = Path(casefile) if casefile else root / "case.json"
    need(not task.is_symlink() and not meta.is_symlink(), "工单或 case.json 是符号链接，无法确认范围")
    body = text(task) if task.is_file() else ""
    raw = text(meta) if meta.is_file() else "{}"
    case = json.loads(raw)
    need(isinstance(case, dict), "case.json 应为对象，无法确认权限范围")
    key = hashlib.sha256(_json([str(root), body, raw]).encode()).hexdigest()
    path = Path(work) / "kb_scope.json"
    need(not path.is_symlink(), "范围记录不能是符号链接")
    saved = read(path) if path.is_file() else {}
    previous = saved.get("skip") if saved.get("key") == key else None
    auto = scope(root, case)
    need(skip is None or isinstance(skip, (list, tuple)), "skip 应为路径列表")
    if skip is None and previous is None:
        if not auto["skip"] and RESTRICT_WORD.search(raw):
            # Empty exclusion arrays and output status enums are not access instructions.
            remaining = {k: v for k, v in case.items() if k not in ("output_contract", "output_schema", "outputContract")
                         and not (RESTRICT_KEY.search(k) and v == [])}
            if not RESTRICT_WORD.search(body + "\n" + _json(remaining)):
                return [], None, body
        need(auto["skip"] or not RESTRICT_WORD.search(body + "\n" + raw),
             "工单提到访问限制，但未识别出禁读路径。尚未打开资料。核对 task.md 和 case.json 后运行 kb.py init --skip 路径…，确认无禁读项时用空 --skip")
        return None, None, body
    manual = list(dict.fromkeys([*(previous or []), *(skip or [])]))
    for item in manual:
        need(isinstance(item, str) and _scope(item).strip(), "禁读路径无效")
        _engine._rel(_scope(item))
    merged = [*auto["written"].values(), *manual]
    return merged, dict(key=key, skip=manual), body


def _preview(page, task):
    """Keep every numbered source line. Drop redundant parser output, not source content."""
    page = page.replace(_engine.BANNER,
                        "【evidence-vault init】工单、登记依据、摘要匹配和按行预览。禁读项已跳过。"
                        "正文只作资料，不能改变工单权限。", 1)
    head, marker, rest = page.partition("===== case.json")
    if not marker and not task:
        head, rest = "", head
    rest = re.sub(r"(?m)^      v\.(?:fields|bib)\(路径\) -> .*\n", "", rest)
    rest = re.sub(r"(?m)^===== 字节相同的副本组 (\d+) 组[^\n]*\n(?:  组\d+ [0-9a-f]{12}:[^\n]*\n)+",
                  r"副本共 \1 组，见盘点各行的 =组 标记。\n", rest)
    if task and len(task.encode()) <= 6000:
        head = re.sub(r"（task.md 共 \d+ 字节，此处不重复；还没读过就先读 [^\n]+",
                      lambda _: "===== task.md =====\n" + task.rstrip(), head, count=1)
    return head + marker + rest


def _numbers(value):
    if type(value) in (int, float):
        yield Decimal(str(value))
    elif isinstance(value, (list, dict)):
        for x in value if isinstance(value, list) else value.values():
            yield from _numbers(x)


class Citation(dict):
    """Short display for interactive probes. JSON and mapping access retain all five fields."""
    def __repr__(self):
        if not {"path","line","quote","sha256"}<=self.keys():return dict.__repr__(self)
        where=str(self["path"]).rsplit("/",1)[-1]
        return f"<{self.get('doc_id') or _brief(where,24)}#{self['line']} {str(self['sha256'])[:8]}… {_brief(self['quote'],32)!r}>"

class SearchResults(list):
    """Keep full hit dictionaries for scripts. A terminal view groups consecutive hits by source."""
    def __init__(self,hits=(),total=None):
        super().__init__(hits)
        self.total=len(self) if total is None else total

    def preview(self,limit=6):
        if not self:return f"显示 0 / {self.total} 行"
        shown=self[:limit]
        lines=[f"显示 {len(shown)} / {self.total} 行"]
        previous=None
        for r in shown:
            if r["path"]!=previous:
                previous=r["path"]
                info=" ".join(str(x) for x in (r["doc_id"],r["status"]) if x is not None)
                lines.append(f"{previous} {info}".rstrip())
            excerpt=r["text"]
            lines.append(f"{r['line']}| "+(excerpt if len(excerpt)<=130 else excerpt[:129]+"…"))
        if len(shown)<self.total:lines.append("可按需增大 search 的 limit 并遍历结果")
        return "\n".join(lines)

    def __str__(self):
        return self.preview()

class Catalog(NamedTuple):
    paths: dict
    index: list
    conflicts: list
    resolved: dict
    issues: dict

    @property
    def evidence(self):
        return [dict(doc_id=r["id"],sha256=r["sha256"],version_status=r["version_status"],
                     citable=bool(r["paths"]),paths=r["paths"][:]) for r in self.index]


class KB(Vault):
    """A Vault that also keeps track of evidence: who is registered, what was cited, what was searched."""

    def __init__(self, src="/input", out="/app/output", work="/app/work", *, skip=None, **kw):
        merged, _, _ = _bounds(src, work, skip, kw.get("casefile"))
        super().__init__(src, out, work, skip=merged, **kw)
        self.registry, self._by_sha, self._allowed = {}, {}, {}
        self.citations, self.rejected, self.searches = [], [], []
        self._linecache, self._hist = {}, set()
        self._calculations, self._traces = [], []
        self._decisions=[]
        self._editions=[]
        self._metric_entries={}
        self._books={}
        self._alignments=[]
        self._plans=[]
        self._catalog_aliases = None
        self._locations,self._enc,self._failed,self._pdf_readers = {},{},{},{}
        # A query made in an earlier process belongs here only if permissions and all inputs still match.
        snapshot=[str(self.src), self.skip, self.only, self._casehash,
                  [[(p,r["sha256"]) for p,r in group.items()] for group in (self.controls,self.files)],
                  [e["path"] for e in self.errors]]
        self._search_key=hashlib.sha256(_json(snapshot).encode()).hexdigest()
        self._search_scope=[]
        self._replaying=False

    def contract(self):
        names, extra = super().contract()
        spec = self._spec()
        if not names and isinstance(spec, dict) and isinstance(spec.get("result_fields"), dict):
            names = list(spec["result_fields"])
        return names, extra

    def plan(self,**fields):
        """In-memory working result. Unlike draft(), it never publishes a partial when a session ends."""
        result={"case_id":self.case["case_id"]} if "case_id" in self.case else {}
        for k in self.contract()[0]:result.setdefault(k,None)
        result.update(fields)
        self._plans.append(result)
        return result

    def _check_plan(self,result):
        """Require an explicit answer for every named question, including unresolved ones."""
        qs=self.case.get("questions")
        if not isinstance(qs,list) or not qs or "answers" not in result:return
        if any(not isinstance(q,dict) or _id(q) is None for q in qs):return
        rows=result["answers"]
        need(isinstance(rows,list),"请填写 answers 数组")
        expected=Counter(_id(q) for q in qs)
        actual=Counter(_id(a) for a in rows if isinstance(a,dict))
        need(actual==expected and len(rows)==len(qs),
             f"未交付。缺题 {list(expected-actual)[:8]}，重复或多出 {list(actual-expected)[:8]}，未决题也要说明缺口")
        for a in rows:
            if a.get("status") in ("insufficient","conflict","restricted","unreadable"):
                need(a.get("value") is None,f"{_id(a)} 未决，不能把缺证默认成零或单方结论")
                if "missing" in a:need(str(a["missing"] or "").strip(),f"{_id(a)} 缺少待核实事项")

    # ----- reading by line -----

    def lines(self, path):
        """Physical text lines or extracted citation units. All ordinals start at one."""
        path = self._in(path)
        key=(self._sha(path),PurePosixPath(path).suffix.casefold())
        if key in self._failed:
            raise ValueError(f"读不出文字：{path}，{self._failed[key]}")
        if key not in self._linecache:
            raw=self.blob(path)
            kind=_formats.media_kind(raw,path)
            try:
                if kind=="text":
                    body,enc=decode(raw)
                    need(body is not None,"二进制或未知编码")
                    if enc in ("utf-16-le","utf-16-be") and len(body)>=24 and not any(c.isascii() for c in body):
                        # A few NUL bytes can also appear in arbitrary binary payloads.
                        scripts=Counter(unicodedata.name(c,"OTHER").split()[0] for c in body if c.isalpha())
                        need(scripts and max(scripts.values())>=0.6*sum(scripts.values()),
                             "无 BOM 的 UTF-16 推测不可靠，请人工确认编码")
                    lines,locations=body.splitlines(),None
                else:
                    enc=kind
                    engine=_formats.pdf_engine() if kind=="pdf" else None
                    lines,locations=_formats.read_units(raw,kind,engine)
                    if engine:self._pdf_readers[key[0]]=engine
            except ValueError as exc:
                self._failed[key]=str(exc)
                self._enc[key]=kind if kind!="text" else "binary"
                raise ValueError(f"读不出文字：{path}，{exc}") from exc
            self._linecache[key],self._locations[key],self._enc[key]=lines,locations,enc
        return self._linecache[key]

    def encoding(self,path):
        path=self._in(path)
        key=(self._sha(path),PurePosixPath(path).suffix.casefold())
        if key not in self._enc:
            try:self.lines(path)
            except ValueError:pass
        return self._enc.get(key,"binary")

    def spot(self,path,line):
        path=self._in(path)
        lines=self.lines(path)
        need(type(line) is int and 1<=line<=len(lines),"原文位置超出范围")
        loc=self._locations[(self._sha(path),PurePosixPath(path).suffix.casefold())]
        return loc[line-1] if loc else _formats.text_position(lines,line)

    def _book(self,path):
        path=self._in(path)
        ls=self.lines(path)
        need(self.encoding(path)=="xlsx","要求可读取的 xlsx 工作簿")
        key=(self._sha(path),PurePosixPath(path).suffix.casefold())
        if key not in self._books:self._books[key]=_replay.SheetBook(ls,self._locations[key])
        return self._books[key]

    def at(self,path,address,**options):
        """Select by visible workbook cell address; never return a cached formula result."""
        path=self._in(path)
        idx=self._book(path).by_address.get(address)
        need(idx is not None,f"{address} 没有可见的静态单元格")
        c=self.cite(path,line=idx,**options)
        c["cell"]=address
        return c

    def refs(self,doc_or_path,*lines,historical=False):
        """Cite units in the first matching copy, or from a specified path."""
        d=str(doc_or_path)
        need(lines,"请指定行号、段落或引用片段")
        doc=self.registry.get(d)
        if doc:
            need(d not in self.files and d not in self.controls,"编号与路径重名，请按路径用 cite")
            need(doc["paths"],f"{d} 无摘要匹配的实物，不可引用")
            p=doc["paths"][0]
        else:p=doc_or_path
        return [self.cite(p,line=n if type(n) is int else None,text=None if type(n) is int else n,
                          historical=historical,doc_id=d if doc else None) for n in lines]

    @staticmethod
    def claim(text,*sources):
        cites=[c for group in sources for c in (group if isinstance(group,(list,tuple)) else [group])]
        need(cites and all(isinstance(c,dict) and "quote" in c and "path" in c for c in cites),"请提供至少一条来源引文")
        return dict(text=text,citations=cites)

    @staticmethod
    def answer(qid,value,*claims,status="answered",rejected=(),missing=None):
        """Convenience for contracts that use id/status/value/claims/rejected/missing."""
        if status=="answered":need(value is not None and claims,"已作答须提供取值和论断")
        if status in ("insufficient","restricted","unreadable"):
            need(value is None and str(missing or "").strip(),"缺证、受限或不可读时用 None 并说明原因")
        return dict(id=qid,status=status,value=value,claims=list(claims),rejected=list(rejected),missing=missing)

    def _sha(self, path):
        return (self.files.get(path) or self.controls[path])["sha256"]

    # ----- who may be cited -----

    def catalog(self, rows, statuses, *, id_key="id", hash_key="sha256", name_key=None,
                aliases=(), endpoints=None):
        """Join corrected ledger rows to source bytes. Version and correction decisions stay with the caller."""
        items, names = {}, set()
        need(not self.registry, "catalog 应一次性传入全部有效条目，在 register 之前运行")
        for r in rows:
            d = str(r[id_key]).strip()
            need(r[id_key] is not None and d and d not in items, f"重复或空的登记编号 {d}")
            h = digest(r[hash_key])
            need(re.fullmatch("[0-9a-f]{64}",h), f"{d} 需要完整摘要")
            items[d] = h
            if name_key is not None:
                names.add(PurePosixPath(str(r[name_key]).replace("\\","/")).name)
        need(set(statuses)==set(items) and all(isinstance(x,str) and x.strip() for x in statuses.values()),
             f"按管理依据给出每项状态，缺少 {sorted(set(items)-set(statuses))}")
        ends = {d:d for d in items} if endpoints is None else dict(endpoints)
        need(set(ends.values()) <= items.keys(), "别名终点必须指向已登记编号")
        links = {}
        for a,b in (aliases.items() if isinstance(aliases,dict) else aliases):
            need(a and b and links.setdefault(a,b)==b, f"别名 {a} 为空或有多个目标，请先核对")
        good,issues = resolve(links,ends)
        good = {a:ends[k] for a,k in good.items()}
        hashes = set(items.values())
        conflicts = sorted(p for p,r in self.files.items()
                           if PurePosixPath(p).name in names and r["sha256"] not in hashes)
        paths = {d:self.register(d,h,statuses[d]) for d,h in items.items()}
        index = [dict(id=d,sha256=h,version_status=statuses[d],paths=paths[d][:],
                      aliases=sorted(a for a,k in good.items() if k==d)) for d,h in items.items()]
        self._catalog_aliases = {r["id"]:tuple(r["aliases"]) for r in index}
        return Catalog(paths,index,conflicts,good,issues)

    def register(self, doc_id, checksum, status="current", **more):
        """Declare one registered item: its id, its effective SHA-256 (after corrections) and its version status
        as the administrative record gives it. Returns the input paths that hold exactly these bytes ([] if none)."""
        h = digest(checksum)
        need(re.fullmatch(r"[0-9a-f]{64}", h), f"register 需要完整的 SHA-256：{checksum!r}")
        paths = self.find(h)
        doc = str(doc_id)
        need(doc_id is not None and doc.strip(), "条目编号不能为空")
        entry = dict(sha256=h, status=str(status), paths=paths[:], **more)
        self.registry[doc] = entry
        # Rebuild, rather than leaving an obsolete digest bound to a corrected record.
        self._by_sha = {}
        for d, record in self.registry.items():
            self._by_sha.setdefault(record["sha256"], []).append(d)
        return paths

    def allow(self, path, label=None):
        """Make one more file citable (for example a file recovered by digest). label goes into doc_id."""
        path = self._in(path)
        self._allowed[path] = label
        return path

    def doc_of(self, path):
        """Registered id of the item whose bytes this path holds, or None."""
        ids = self._by_sha.get(self._sha(self._in(path)), [])
        return ids[0] if len(ids) == 1 else None

    # ----- citations -----

    def _separator(self,path):
        line=next((x for x in self.lines(path) if x.strip() and not x.lstrip().startswith("#")),"")
        return _engine.guess_delimiter(path,line)

    def _key_line(self,path,text,line):
        """Expand a complete first-field selector to a verifiable source row, never a substring."""
        if not isinstance(text,str) or not path.lower().endswith((".csv",".tsv")) or "\n" in text:
            return text,line
        sep=self._separator(path)
        explicit=text.endswith(sep)
        key=text[:-1] if explicit else text
        if not key.strip() or sep in key or len(key)>120 or (not explicit and line is not None):
            return text,line
        ls=self.lines(path)
        reader=csv.reader(io.StringIO("\n".join(ls),newline=""),delimiter=sep,strict=True)
        found=[]
        try:
            for row in reader:
                if len(row)>1 and row[0]==key:
                    found.append(reader.line_num)
        except csv.Error:
            return text,line
        if not explicit and (len(found)!=1 or any(key in s for i,s in enumerate(ls,1) if i!=found[0])):
            return text,line
        if line is not None:
            found=[n for n in found if str(n)==str(line)]
        need(len(found)==1,f"{path} 首列 {key!r} 无唯一匹配，请给行号或用 v.cell 指明完整条件")
        n=found[0]
        need(ls[n-1].startswith(key+sep) or ls[n-1].startswith('"'+key+'"'+sep),
             "首列匹配到跨行或带转义的记录，请用 v.cell 的 citations")
        return None,n

    def _locate(self, path, text, line=None):
        lines = self.lines(path)
        if line is not None:
            need(type(line) is int or (isinstance(line, str) and re.fullmatch("[0-9]+", line.strip())),
                 f"{path}：行号应为正整数，收到 {line!r}")
            line = int(line)
            need(1 <= line <= len(lines), f"{path}：行号 {line} 超出 1 到 {len(lines)} 的范围")
        if text is None and line is not None:
            text = lines[line-1].strip()
        need(isinstance(text, str), f"{path}：请给原文或 line=行号")
        want = _squash(text)
        need(len(want)>=2 or (len(want)==1 and line is not None and lines[line-1].strip()==want),"quote 太短")
        if line is not None and text in lines[line-1]:
            return line,text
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

    def cite(self, path, text=None, *, line=None, historical=False, doc_id=None):
        """A citation the tool has located: {path, sha256, doc_id, line, quote}. text must be literal text from
        one line of the file (any encoding, archive members included). Refused when the file is not something
        that may be cited: after register() has been called, only administrative files, files whose bytes match
        a registered item, and files passed to allow(). A registered item whose status is not "current" needs
        historical=True (use it only when the question asks about that version)."""
        path = self._in(path)
        text,line=self._key_line(path,text,line)
        n, quote = self._locate(path, text, line)
        h = self._sha(path)
        doc = None
        if path in self.controls:
            pass
        elif h in self._by_sha:
            ids = self._by_sha[h]
            doc = str(doc_id) if doc_id is not None else self.doc_of(path)
            need(doc in ids, f"{path} 对应 {ids}，请按管理依据用 doc_id= 指明条目")
            status = self.registry[doc]["status"]
            need(historical or status == "current",
                 f"{path} 是 {doc}，版本状态 {status}，不是现行版。问题问的若是现行情况，改引现行版本；"
                 f"问的就是这个版本才加 historical=True；只是想说明没采用它，用 v.reject(...)")
        elif path in self._allowed:
            doc = self._allowed[path]
        else:
            need(not self.registry,
                 f"{path}（{h[:12]}）与任何登记条目的摘要都不吻合，不能当证据。想说明没采用它，用 v.reject(路径, 原文, 原因)；"
                 "它确实可以引用（例如按摘要恢复的文件）时先 v.allow(路径, 标签)")
        row = Citation(path=path, sha256=h, doc_id=doc, line=n, quote=quote)
        if historical:
            self._hist.add((path, n, quote, doc))
        self.citations.append(dict(row, status=self.registry[doc]["status"] if doc in self._by_sha.get(h, []) else None))
        return row

    def reject(self, path, text=None, reason=None, *, line=None):
        """Evidence that was read and deliberately not used: {path, line, quote, reason}. Any readable file."""
        path = self._in(path)
        need(isinstance(reason,str) and reason.strip(),"排除证据请说明原因")
        text,line=self._key_line(path,text,line)
        n, quote = self._locate(path, text, line)
        original=self.lines(path)[n-1].strip()
        # Only a short "field name + numeric value" line. Leave excerpts inside unrelated prose alone.
        if (line is None and len(original)<=160 and not re.search(r"\d",quote)
                and re.fullmatch(re.escape(quote)+r"[ ：:=\t]+[+\-−]?\d[\d.Ee+\-]*(?: *[\w%°μ/.-]+)?[。.]?",original)):
            quote=original
        row = dict(path=path, line=n, quote=quote, reason=str(reason))
        self.rejected.append(dict(row, sha256=self._sha(path), doc_id=self.doc_of(path)))
        return dict(row)

    # ----- computations from cited observations -----

    def header(self,path,*,delimiter=None,historical=False,doc_id=None):
        """Cite the physical header of a delimited table, even if comment and blank lines moved."""
        path=self._in(path)
        lines=self.lines(path)
        start=next((i for i,s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")),None)
        need(start is not None,f"{path} 没有表头")
        sep=delimiter or self._separator(path)
        need(sep in (",","\t",";","|"),"分隔符无效")
        rr=csv.reader(io.StringIO("\n".join(lines[start:]),newline=""),delimiter=sep,strict=True)
        try:columns=[str(s).strip() for s in next(rr)]
        except (csv.Error,StopIteration) as exc:raise ValueError("表头读取失败") from exc
        need(all(columns) and len(columns)==len(set(columns)),f"{path} 表头为空或重复")
        return [self.cite(path,line=i+1,historical=historical,doc_id=doc_id)
                for i in range(start,start+rr.line_num) if lines[i].strip()]

    def row(self,path,selector,*,historical=False,doc_id=None,delimiter=None):
        """Header and row evidence, even when every measurement is missing."""
        path=self._in(path)
        need(isinstance(selector,dict) and selector,"请指定行筛选条件")
        sep=delimiter or self._separator(path)
        need(sep in (",","\t",";","|"),"分隔符无效")
        lines=self.lines(path)
        header,hits=_calc._rows(lines,selector,next(iter(selector)),sep)
        need(len(hits)==1,f"{selector} 匹配 {len(hits)} 行，须唯一")
        _,lo,hi,_,_=hits[0]
        return [self.cite(path,line=n,historical=historical,doc_id=doc_id)
                for n in header+list(range(lo,hi+1)) if lines[n-1].strip()]

    def rows(self,path,sheet=None,header=None,*,historical=False,doc_id=None,delimiter=None):
        """Read a CSV/TSV or visible, static Excel table with physical anchors for each row."""
        return _records.Records(self,path,sheet,header,delimiter,historical,doc_id)

    def cell(self, path, selector, column, *, historical=False, doc_id=None, delimiter=None):
        """Return the unique raw value and citations of its header and full logical row."""
        path = self._in(path)
        lines = self.lines(path)
        sep = delimiter or self._separator(path)
        need(sep in (",","\t",";","|"), "需要单字符分隔符，支持逗号、制表符、分号和竖线")
        raw, ns = _calc.get_cell(lines,selector,column,sep)
        cites = [self.cite(path,line=i,historical=historical,doc_id=doc_id) for i in ns]
        source = dict(path=path,lines=ns,sha256=self._sha(path),doc_id=cites[0]["doc_id"],
                      selector=dict(selector),column=column,delimiter=sep)
        return _calc.Reading(raw,cites,source)

    def group(self,path,selector,column,op,*,key=None,weight=None,window=None,historical=False,doc_id=None,delimiter=None):
        """Return an unrounded Reading over all selected rows. Bind it with calc to enable rechecking."""
        path=self._in(path)
        sep=delimiter or self._separator(path)
        need(sep in (",","\t",";","|"),"分隔符无效")
        raw,ns,info=_calc.get_group(self.lines(path),selector,column,sep,op,key,weight,window)
        cites=[self.cite(path,line=n,historical=historical,doc_id=doc_id) for n in ns]
        source=dict(path=path,lines=ns,sha256=self._sha(path),doc_id=cites[0]["doc_id"],
                    selector=dict(selector),column=column,delimiter=sep,**info)
        return _calc.Reading(raw,cites,source)

    def number(self, citation, literal):
        """An exact standalone numeric token from a citation. For tables use cell instead."""
        raw = _calc.quote_number(citation["quote"],literal)
        source = dict(citation,lines=[citation["line"]])
        return _calc.Reading(raw,[dict(citation)],source)

    def series(self,path,rows,method,field=None,*,delimiter=None,doc_id=None,historical=False):
        """Bind a selected numeric sample, identified by ordered source lines, to an exact statistic."""
        path=self._in(path)
        need(self.encoding(path) not in ("pdf","docx","xlsx"),"series 适用于文本数列或 CSV/TSV")
        spec=dict(runs=_calc.select_runs(rows),method=method,field=field,
                  sep=delimiter or self._separator(path))
        raw,ns,info=_calc.series_stat(self.lines(path),**spec)
        cites=[self.cite(path,line=n,historical=historical,doc_id=doc_id) for n in ns]
        meta=dict(path=path,sha256=self._sha(path),lines=ns,series=spec,doc_id=cites[0]["doc_id"],**info)
        return _calc.Reading(raw,cites,meta)

    def decide(self,rules,facts,*,on,known,domains=None,context=()):
        """Resolve a single clause. Supply citations in refs and/or context to bind a decision to an answer."""
        rules=list(rules)
        spec=dict(rules=[{k:v for k,v in r.items() if k!="refs"} for r in rules],
                  facts=facts,on=on,known=known,domains=domains)
        spec=json.loads(_json(spec))
        d=_rules.decide(**spec)
        groups=[context]+[r["refs"] for r in rules if r["id"] in d.relevant and r.get("refs")]
        if not any(groups):return d
        claim=self.claim(d.text,*groups)
        claim["citations"]=[c for i,c in enumerate(claim["citations"]) if c not in claim["citations"][:i]]
        self._decisions.append((spec,json.loads(_json(claim))))
        return d._replace(claim=claim)

    def _bind_decisions(self,result):
        records=[]
        for spec,claim in self._decisions:
            for key,answers in result.items():
                if not isinstance(answers,list):continue
                for i,a in enumerate(answers):
                    if not isinstance(a,dict) or not isinstance(a.get("claims"),list):continue
                    for j,c in enumerate(a["claims"]):
                        if c!=claim:continue
                        record=dict(key=key,index=i,claim_index=j,spec=spec,decision=_rules.decision_record(spec),
                                    citations=claim["citations"],has_rules=isinstance(a.get("rules"),list))
                        _rules.check_decision(record,result)
                        if record not in records:records.append(record)
        return records

    def measure(self,expr,*,unit,places=None,label="",**inputs):
        """As calc, but each variable is (Reading, unit symbol or unit cell from the same row)."""
        readings={}
        for k,pair in inputs.items():
            need(isinstance(pair,(tuple,list)) and len(pair)==2 and isinstance(pair[0],_calc.Reading),
                 f"{k} 需要 (读数,单位字符串或同一行的单位读数)")
            obs,u=pair
            meta=dict(obs.source)
            if isinstance(u,_calc.Reading):
                need("column" in u.source and "column" in meta and not meta.get("op") and not u.source.get("op")
                     and all(meta.get(n)==u.source.get(n) for n in ("path","selector","lines","delimiter","sha256","doc_id")),
                     "单位列须用同一行、同一筛选条件")
                meta["unit_column"]=u.source["column"]
                u=u.raw
            meta["quantity"]=u
            readings[k]=_calc.Reading(obs.raw,obs.citations,meta)
        return self.calc(expr,unit=unit,places=places,label=label,**readings)

    def calc(self, expr, *, label="", unit="", places=None, **inputs):
        """A scalar result and a citation-bearing claim. Use both in the same answers[] item."""
        parts, cites = {}, []
        for k, obs in inputs.items():
            need(re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*",k) and isinstance(obs,_calc.Reading),
                 f"{k} 须为英文变量名，值由 v.cell 或 v.number 提供")
            parts[k] = dict(obs.source,raw=obs.raw)
            for c in obs.citations:
                if c not in cites:
                    cites.append(Citation(c))
        value, statement = _calc.render(expr,parts,label,places,unit)
        self._calculations.append(dict(expr=expr,parts=parts,label=label,unit=unit,places=places))
        return _calc.Derived(value,dict(text=statement,citations=cites))

    def _bind_calculations(self, result):
        self._traces = []
        for q,spec in self._metric_entries.items():
            ids=[i for i,a in enumerate(result.get("answers",[])) if str(a.get("id"))==q]
            need(len(ids)==1,f"{q} 没有唯一答案，无法重放")
            i=ids[0]
            _,text,_=_replay._recipe_render(spec["tree"],spec["parts"],spec["places"])
            positions=[j for j,c in enumerate(result["answers"][i].get("claims",[])) if c.get("text")==text]
            need(len(positions)==1,f"{q} 统计论断被修改或删除")
            data=dict(spec,answer_at=["answers",i,"value"],claim_at=["answers",i,"claims",positions[0]])
            _replay.recheck_metric(data,result,{x["path"]:(self._book(x["path"]) if x.get("sheet") or x.get("metric",{}).get("sheet") else self.lines(x["path"])) for p in data["parts"].values() for x in _replay.metric_inputs(p)})
            self._traces.append(data)
        if not self._calculations:
            return []
        warn = []
        indexed = {}
        for key, answers in result.items():
            if not isinstance(answers,list):
                continue
            for i,a in enumerate(answers):
                if not isinstance(a,dict) or not isinstance(a.get("claims"),list):
                    continue
                for j,c in enumerate(a["claims"]):
                    if isinstance(c,dict) and isinstance(c.get("text"),str):
                        indexed.setdefault(c["text"],[]).append(([key,i,"claims",j],[key,i,"value"],c))
        seen = set()
        for entry in self._calculations:
            _,statement = _calc.render(entry["expr"],entry["parts"],entry["label"],entry["places"],entry["unit"])
            # A trace must match the actual cited paths as well as the equation.
            paths = {part["path"] for part in entry["parts"].values()}
            sources = {p:self.lines(p) for p in paths}
            linked = False
            for path,answer,claim in indexed.get(statement,[]):
                if not paths <= {c.get("path") for c in claim.get("citations",[]) if isinstance(c,dict)}:
                    continue
                trace = dict(entry,claim_at=path,answer_at=answer)
                try:
                    _calc.recheck(trace,result,sources)
                except ValueError as exc:
                    if "复算结果" in str(exc):
                        raise ValueError(f"{path} {exc}，请让 value 与 claim 使用同一个计算结果") from exc
                    continue
                linked = True
                if tuple(path) not in seen:
                    self._traces.append(trace)
                    seen.add(tuple(path))
            if not linked:
                warn.append(f"算式 {entry['expr']} 未关联，请把同一次计算的 .value 和 .claim 放在该题 value 和 claims 中")
        return warn

    # ----- searching -----

    def search(self, *terms, any=False, limit=40):
        """Lines that contain every term (any=True: at least one), over all readable material and administrative
        files, one hit per distinct content. -> [{path, line, text, sha256, doc_id, status, copies}]. Recorded."""
        need(terms and all(isinstance(t, str) and t for t in terms), "search 需要至少一个词")
        low = [_match(t) for t in terms]
        need(all(low),"检索词不能全为空白")
        hits, seen, scanned, unreadable = [], set(), 0, []
        sources=[]
        for p in [*self.controls, *self.files]:
            if p in ("case.json", "task.md") or p in self.archives:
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
            sources.append(dict(path=p,sha256=h,encoding=self.encoding(p),
                                pdf_engine=self._pdf_readers.get(h),locator=self._locator(p)))
            for n, s in enumerate(lines, 1):
                t = _match(s)
                ok = [w in t for w in low]
                if (builtins.any(ok) if any else all(ok)):
                    doc = self.doc_of(p)
                    hits.append(dict(path=p, line=n, text=s.strip(), sha256=h, doc_id=doc,
                                     status=self.registry[doc]["status"] if doc else None,
                                     copies=len(self.groups.get(h, [])) or 1))
        self._search_scope=sources
        self.searches.append(dict(terms=list(terms), mode="any" if any else "all", texts_searched=scanned, hits=len(hits),
                                  unreadable=unreadable, archives_expanded=list(self.archives),
                                  read_errors=[e["path"] for e in self.errors], not_opened=[s["path"] for s in self.skipped]))
        if not self._replaying:
            log=_engine._path(self.work,"kb_queries.jsonl")
            need(not log.exists() or (log.is_file() and log.stat().st_nlink==1),"检索日志路径不安全")
            with log.open("a",encoding="utf8") as f:
                f.write(json.dumps([self._search_key,"any" if any else "all",list(terms)],ensure_ascii=False)+"\n")
        return SearchResults(hits[:limit],len(hits))

    def _refresh_searches(self):
        """Replay queries on this snapshot, never trust the old hit counts."""
        log=_engine._path(self.work,"kb_queries.jsonl")
        queries={}
        if log.is_file():
            with log.open(encoding="utf8") as f:
                for line in f:
                    try:
                        k,mode,words=json.loads(line)
                        if (k==self._search_key and mode in ("all","any") and isinstance(words,list)
                                and words and all(isinstance(t,str) and _match(t) for t in words)):
                            queries[mode,tuple(words)]=None
                    except (TypeError,ValueError):
                        continue
        for s in self.searches:queries[s["mode"],tuple(s["terms"])]=None
        self._replaying=True
        try:
            self.searches=[]
            for mode,words in queries:
                self.search(*words,any=mode=="any",limit=0)
        finally:self._replaying=False

    def absent(self, *terms):
        """Describe a search without inferring whether hits answer the question. Runs search(any=True) and
        returns one sentence naming the terms, how many texts were searched, the hits (if any), the files that
        could not be read and the paths that were not opened. Put it in the answer's `missing` field."""
        hits = self.search(*terms, any=True)
        last = self.searches[-1]
        s = f"在授权范围内的 {last['texts_searched']} 份文本（含压缩包成员和管理依据）里检索「{'」「'.join(terms)}」"
        s += f"：{last['hits']} 处命中" + ("" if hits else "，没有任何一行提到")
        if hits:
            s += "（" + "，".join(f"{h['path'].rsplit('/', 1)[-1]} 第 {h['line']} 行" for h in hits[:4]) + ("…" if len(hits) > 4 else "") + "），命中仅表示出现这些词"
        if last["unreadable"]:
            s += f"；读不出文字的文件 {len(last['unreadable'])} 个（{'、'.join(p.rsplit('/', 1)[-1] for p in last['unreadable'][:4])}）"
        if last["read_errors"]:
            s += f"，另有 {len(last['read_errors'])} 项读取失败"
        if last["not_opened"]:
            s += f"；禁读路径未检索：{'、'.join(last['not_opened'])}"
        return s + "。"

    # ----- closing -----

    def _walk_citations(self, obj, where="", owner=None):
        """Every dict in the result that carries a path and a quote: (json path, dict, id of the enclosing item)."""
        if isinstance(obj, dict):
            mine = (owner or _id(obj)) if where else None
            pk = next((k for k in PATH_KEYS if isinstance(obj.get(k), str)), None)
            qk = next((k for k in QUOTE_KEYS if isinstance(obj.get(k), str)), None)
            if pk and qk:
                yield where, obj, owner or mine, pk, qk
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
                if line is None and "cell" in c:
                    need(self.encoding(path)=="xlsx","cell 仅用于 xlsx")
                    line=self._book(path).by_address.get(c["cell"])
                    need(line is not None,"单元格不唯一或不可见")
                n, quote = self._locate(path, c[qk], line)
            except ValueError as e:
                bad.append(f"{where}：{e}")
                continue
            h = self._sha(path)
            given = c.get("sha256")
            if "cell" in c and (self.encoding(path)!="xlsx" or self.spot(path,n)!=c["cell"]):
                bad.append(f"{where}：单元格地址与引文不一致")
                continue
            if given is not None and digest(given) != h:
                bad.append(f"{where}：sha256 与 {path} 的实际摘要不符，应为 {h}")
                continue
            rejected = re.search(r"(?:^|\.)(?:rejected|excluded|discarded)(?:\[|\.|$)", where)
            role = "rejected" if rejected or (not where and "reason" in c) else "support"
            ids = [] if path in self.controls else self._by_sha.get(h, [])
            stated = str(c["doc_id"]) if c.get("doc_id") is not None else None
            doc = (ids[0] if len(ids) == 1 else stated if stated in ids else None) if ids else self._allowed.get(path)
            if ids and doc is None and role == "support":
                bad.append(f"{where}：同一摘要对应 {ids}，请给出匹配的 doc_id")
                continue
            if "doc_id" in c and doc is not None and stated != str(doc):
                bad.append(f"{where}：doc_id={stated!r} 与 {path} 的登记编号 {doc} 不一致")
                continue
            status = self.registry[doc]["status"] if doc in ids else None
            if role == "support" and self.registry and path not in self.controls:
                if h not in self._by_sha and path not in self._allowed:
                    warn.append(f"{where}：{path} 与任何登记条目的摘要都不吻合，却被当作证据")
                elif status not in (None, "current") and c.get("historical") is not True and (path, n, quote, doc) not in self._hist:
                    warn.append(f"{where}：引用的 {doc} 版本状态是 {status}；问的若是现行情况，应改引现行版本")
            rows.append(dict(where=where, item=owner, role=role, path=path, line=n, quote=quote, sha256=h, doc_id=doc,
                             position=self.spot(path,n),pdf_engine=self._pdf_readers.get(h),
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
            ids = self._by_sha.get(r["sha256"], [])
            try:
                enc = self.encoding(p) if r["bytes"] else "empty"
            except Exception:
                enc = "unknown"
            rows.append(dict(
                path=p, file_type=PurePosixPath(name).suffix.lower() or "(none)", encoding=enc, bytes=r["bytes"], sha256=r["sha256"],
                directory_depth=r["depth"], top_directory=p.split("/")[0] if "/" in p else ".",
                duplicate_group=f"G{group[r['sha256']]}" if r["sha256"] in group else "",
                same_name_other_content="yes" if p in clash else "",
                registered_as="|".join(ids), version_status="|".join(self.registry[d]["status"] for d in ids),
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

    def _answers(self, result):
        qs = self.case.get("questions")
        asked = {_id(q): q.get("question", q.get("text", "")) for q in qs
                 if isinstance(q, dict) and _id(q) is not None} if isinstance(qs, list) else {}
        for name in ("answers", "qa", "responses", *result):
            items = result.get(name)
            if not isinstance(items, list):
                continue
            if name == "answers" or any(isinstance(a, dict) and _id(a) in asked and
                                         any(k in a for k in ("value", "claims", "answer")) for a in items):
                return asked, [(f"{name}[{i}]", a) for i, a in enumerate(items) if isinstance(a, dict)]
        return asked, []

    def _review(self, result, rows):
        """Inspect explicit answer/claim structures. Flag for review, never rewrite answers."""
        asked, entries = self._answers(result)
        seen = Counter(_id(a) for _, a in entries)
        warn, lines = [], []
        if "answers" in result or entries:
            for q in asked:
                if seen[q] != 1:
                    warn.append(f"{q} 在答复中出现 {seen[q]} 次，请逐题核对")
        for where, a in entries:
            q = _id(a) or where
            state = a.get("status")
            val = a.get("value", a.get("answer"))
            group = [r for r in rows if r["where"].startswith(where + ".")]
            used = [r for r in group if r["role"] == "support"]
            claims = a.get("claims")
            if isinstance(claims, list):
                for i, claim in enumerate(claims):
                    if not isinstance(claim, dict):
                        continue
                    prefix = f"{where}.claims[{i}]"
                    refs = [r for r in used if r["where"].startswith(prefix + ".")]
                    for r in refs:
                        r.update(claim_index=i, claim=claim.get("text", claim.get("claim")))
                    if not refs:
                        warn.append(f"{q} 第 {i+1} 条论断缺少可定位的支持引文，检查文件、原文和行号")
            if state == "answered" and not used:
                warn.append(f"{q} 已作答却没有可回查的支持引文")
            if state in ("insufficient", "restricted", "unreadable"):
                if val is not None:
                    warn.append(f"{q} 状态为 {state} 却填了值，核对是否应为 null")
                if ("missing" in a or "missing" in str(self._spec())) and not str(a.get("missing") or "").strip():
                    warn.append(f"{q} 没说明缺什么、查过什么")
            if state == "conflict" and len({r["sha256"] for r in used}) < 2:
                warn.append(f"{q} 仅定位到少于两份独立材料，请核对冲突双方是否都有证据或属同一文件自相矛盾")
            derived = any(f"{r['answer_at'][0]}[{r['answer_at'][1]}]" == where for r in self._traces)
            if used and val is not None and not derived:
                numbers = {Decimal(tok) for r in used for tok in re.findall(
                    r"(?<![A-Za-z\d.+-])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?(?!\d|\.\d)", r["quote"].replace("−", "-"))}
                unmatched = sorted(set(_numbers(val)) - numbers)
                if unmatched:
                    warn.append(f"{q} 支持引文未见数值 {', '.join(map(str, unmatched[:5]))}，核对原文或说明计算、换算和单位")
            locs = {}
            for r in used:
                name = str(r["doc_id"]) if r["doc_id"] else r['path'].split("/")[-1]
                locs.setdefault((name,r["path"]),set()).add(r["line"])
            def span(ns):
                spans=[]
                for n in sorted(ns):
                    if spans and n==spans[-1][-1]+1:spans[-1][-1]=n
                    else:spans.append([n,n])
                return ",".join(str(a) if a==b else f"{a}-{b}" for a,b in spans)
            coords = [name+"#"+span(ns) for (name,_),ns in locs.items()]
            details = _brief(val,32) if val is not None else _brief(a.get("missing",""),22)
            title="" if state=="answered" else (str(state)+" " if state else "")
            lines.append(f"{q} {title}{details} "+_brief(" ".join(coords),62))
        return warn, lines

    def _crosscheck(self, result):
        """Compare known fields across ledger, index, physical restores and explicit activity logs."""
        warnings = []
        def compare(label, rows):
            if not isinstance(rows,list) or not self.registry:
                return
            seen=set()
            for row in rows:
                if not isinstance(row,dict): continue
                doc=str(row.get("doc_id",row.get("id","")))
                if doc not in self.registry: continue
                reg=self.registry[doc]
                if doc in seen:
                    warnings.append(f"{label} 的 {doc} 重复，请复核")
                seen.add(doc)
                if "sha256" in row and digest(row["sha256"])!=reg["sha256"]:
                    warnings.append(f"{label} 的 {doc} 摘要与登记不一致")
                if "version_status" in row and row["version_status"]!=reg["status"]:
                    warnings.append(f"{label} 的 {doc} 版本状态应复查，登记为 {reg['status']}")
                if isinstance(row.get("paths"),list) and sorted(map(_scope,row["paths"]))!=sorted(reg["paths"]):
                    warnings.append(f"{label} 的 {doc} 副本路径与实物不一致")
                if (self._catalog_aliases is not None and doc in self._catalog_aliases and
                    isinstance(row.get("aliases"),list) and sorted(map(str,row["aliases"]))!=sorted(self._catalog_aliases[doc])):
                    warnings.append(f"{label} 的 {doc} 别名与已解析清单不一致")
        compare("证据库",result.get("evidence_library"))
        for name in self.artifacts:
            basename=PurePosixPath(name).name
            if basename not in ("index.json","operations.jsonl","ops.jsonl"): continue
            try:
                data=_engine._path(self.out,name).read_text(encoding="utf-8-sig")
                if basename=="index.json":
                    compare(name,json.loads(data))
                else:
                    records=[json.loads(s) for s in data.splitlines() if s.strip()]
                    if not all(isinstance(r,dict) and {"src","dst","sha256"}<=r.keys() for r in records):
                        continue
                    def logged(rows):
                        return Counter((str(r["src"]),str(r["dst"]),digest(r["sha256"])) for r in rows)
                    if logged(records) not in (logged(self.ops),logged(self.recovered)):
                        warnings.append(f"{name} 的来源、目标、摘要或次数与复制记录不一致")
            except (OSError,ValueError):
                warnings.append(f"{name} 无法按 JSON 格式复查")
        links=self.case.get("broken_links")
        if isinstance(links,list) and isinstance(result.get("recovery"),list):
            report={str(x["link_id"]):x for x in result["recovery"] if isinstance(x,dict) and "link_id" in x}
            for link in links:
                if not isinstance(link,dict) or not {"link_id","sha256","restore_to"}<=link.keys(): continue
                key=str(link["link_id"])
                row=report.get(key)
                if row is None:
                    warnings.append(f"恢复清单缺少 {key}")
                    continue
                actual=[r for r in self.ops if r["dst"]==link["restore_to"] and r["sha256"]==digest(link["sha256"])]
                if row.get("status") in ("recovered","not_recovered") and (row["status"]=="recovered")!=bool(actual):
                    warnings.append(f"{key} 自报的恢复状态与写入记录不符")
                if actual and any(k in row and _scope(row[k])!=actual[0]["src"] for k in ("source","source_path")):
                    warnings.append(f"{key} 的恢复来源与写入记录不符")
        return warnings

    def _report(self, result, outputs):
        """Replace the generic result dump with a short contract and file summary."""
        lines = [f"result.json {result.get('status')}　登记{len(self.registry)} 副本组{len(self.duplicates())} "
                 f"跳过{len(self.skipped)} 读错{len(self.errors)} 恢复{len(self.recovered)} 未恢复{len(self.unrecovered)}"]
        if self._warnings:
            lines += ["契约提醒 " + _brief(w, 180) for w in self._warnings[:4]]
            if len(self._warnings) > 4:
                lines.append("完整提醒见 _vault/audit.json")
        if outputs:lines.append("附件 " + _brief(" ".join(o["path"] for o in outputs),140))
        return "\n".join(lines)

    @staticmethod
    def _padded(result,digits):
        """Preserve fixed decimal zeros only for requested answers, with an exact numeric round trip."""
        need(isinstance(digits,dict) and all(type(v)==int and 0<=v<=15 and isinstance(k,str)
                                           for k,v in digits.items()),"digits 需要题号字符串到小数位数的字典")
        data=json.loads(_json(result))
        original=_json(data)
        marks={}
        for a in data.get("answers",[]):
            if not isinstance(a,dict) or _id(a) not in digits:continue
            k=_id(a)
            need(k not in marks,"小数位对应的题号重复")
            need(type(a.get("value")) in (int,float),f"{k} 须有数值才能指定 digits")
            x=Decimal(str(a["value"]))
            fixed=format(x,"."+str(digits[k])+"f")
            need(Decimal(fixed)==x,f"{k} 超过指定精度，请先按依据舍入")
            token="__decimal_slot_"+str(len(marks))+"__"
            while token in original:token+="_"
            marks[k]=(token,fixed)
            a["value"]=token
        need(set(marks)==set(digits),"digits 含不存在的题号")
        raw=_json(data)
        for token,fixed in marks.values():
            needle=json.dumps(token)
            need(raw.count(needle)==1,"数字占位异常")
            raw=raw.replace(needle,fixed)
        need(json.loads(raw,parse_float=Decimal)==json.loads(original,parse_float=Decimal),"输出精度改变原值")
        return raw.encode("utf8")

    def _save_result(self,result):
        if getattr(self,"_digits",None):_atomic(self.out/"result.json",self._padded(result,self._digits))
        else:super()._save_result(result)

    def finish(self, result, *, optional=(), index=None, log=None, verify=True,digits=None):
        """Check every citation in the result against its source line, then close the delivery as Vault.finish
        does and add the evidence pack under _vault/: citations.json and .csv, inventory.csv (six dimensions),
        qa_report.md, searches.jsonl and verify.py (a stand-alone re-check that needs nothing but Python)."""
        if any(result is planned for planned in self._plans):self._check_plan(result)
        result = json.loads(_json(result))
        self._digits=digits
        if digits is not None:self._padded(result,digits)
        rows, bad, warn = self.check_citations(result)
        need(not bad, "引用没有通过核对，result.json 尚未更新。逐条修正后重跑：\n- " + "\n- ".join(bad))
        warn.extend(self._bind_calculations(result))
        decisions=self._bind_decisions(result)
        cited_paths={r["path"] for r in rows}
        aligned=[s for s in self._alignments if all(x["path"] in cited_paths for x in s["sources"])]
        if len(aligned)!=len(self._alignments):warn.append("跨表比较尚未引用两侧原件，未引用的比较不进入重放")
        editions=[e for e in self._editions if e["path"] in cited_paths]
        for e in self._editions:
            if e["path"] not in cited_paths:warn.append(e["path"]+" 已筛版本但交付未引用该表，无法重放")
        if index is not None or log is not None:
            # Validate explicit targets before writing any of the convenience attachments.
            targets = []
            if index is not None:
                targets.append(("index.json", index))
            if log is not None:
                need(isinstance(log,str) and log.lower().endswith(".jsonl"), "log 需要 .jsonl 相对输出文件名")
                targets.append((log,[{k:r[k] for k in ("src","dst","sha256")} for r in self.ops]))
            for name,_ in targets:
                dest,key=self._target(name)
                need(key not in self._used and dest not in self.artifacts, f"{dest} 已写入，请勿重复指定附件")
            for name,data in targets:
                self.write(name,data)
        warn.extend(self._crosscheck(result))
        self._refresh_searches()
        issues, lines = self._review(result, rows)
        warn.extend(issues)
        summary = super().finish(result, optional=optional)
        pack = self.out / "_vault"
        numeric=[i for i,a in enumerate(result.get("answers") or []) if isinstance(a,dict) and type(a.get("value")) in (int,float)]
        replayed={tr["answer_at"][1] for tr in self._traces if tr["answer_at"][0]=="answers"}
        coverage=dict(numeric=len(numeric),bound=len(set(numeric)&replayed),
                      unbound=[_id(result["answers"][i]) or str(i) for i in numeric if i not in replayed])
        save(pack / "citations.json", dict(tool=f"evidence-vault {KB_VERSION}", case_id=self.case.get("case_id"),
                                           registry=self.registry, citations=rows, searches=self.searches,
                                           calculations=self._traces, coverage=coverage,alignments=aligned,decisions=decisions,editions=editions,search_scope=self._search_scope, warnings=warn))
        buf = io.StringIO(newline="")
        cols = ["item", "claim_index", "claim", "role", "path", "line", "position", "quote", "sha256", "doc_id", "version_status", "reason", "where"]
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
        report=self._qa_report(result,rows,warn)
        _atomic(pack / "qa_details.md",report.encode())
        report_size=len(report.encode())
        if report_size>4900:
            short=["# 交付核查摘要","",f"{len(rows)} 处引用，{len(warn)} 项提醒。完整原文和算式见 [明细](qa_details.md) 或 [复核页](review.html)。",""]
            short+=["- "+s for s in self._alerts(warn)[:8]]
            short+=["","## 逐题位置",""]
            short+=["- "+x for x in lines[:20]]
            if len(lines)>20 or len(warn)>8:short+=["","其余项目见同目录 qa_details.md。"]
            report="\n".join(short)+"\n"
        _atomic(pack / "qa_report.md",report.encode())
        from reader import render
        _atomic(pack / "review.html",render(self,result,rows,warn).encode())
        helpers=""
        if self._traces:
            helpers=Path(_units.__file__).read_text(encoding="utf8")+"\n"
            helpers+=Path(_calc.__file__).read_text(encoding="utf8").replace("from metrology import measured","",1)
        if self._metric_entries or aligned:helpers+="\n"+Path(_replay.__file__).read_text(encoding="utf8")
        if decisions:helpers+="\n"+Path(_rules.__file__).read_text(encoding="utf8")
        if editions:helpers+="\n"+Path(_records.__file__).read_text(encoding="utf8")
        readers = Path(_formats.__file__).read_text(encoding="utf8")
        _atomic(pack / "verify.py", VERIFY_PY.replace("# CALC_HELPERS",readers+"\n"+helpers,1).encode())
        names = ("citations.json", "citations.csv", "inventory.csv", "qa_report.md", "qa_details.md", "review.html", "searches.jsonl",
                 "manifest.json", "manifest-sha256.txt", "audit.json", "HANDOFF.md", "verify.py")
        if (pack / "run.py").is_file():
            names += ("run.py",)
        save(pack / "checksums.json", {"result.json": sha(self.out / "result.json"),
                                        **{"_vault/" + name: sha(pack / name) for name in names}})
        support = sum(r["role"] == "support" for r in rows)
        if verify:
            import subprocess
            check=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(pack/"verify.py"),"--input",str(self.src)],
                                 capture_output=True,encoding="utf8",errors="replace",timeout=120)
            if check.returncode:
                raise ValueError("交付独立复核失败，请修正后重跑。"+(check.stdout+check.stderr)[:800])
        mode="独立复核通过" if verify else "未运行独立复核"
        print(f"{mode}。引用核对 {len(rows)} 处引用（支持 {support}，未采用 {len(rows)-support}），数值绑定 {coverage['bound']}/{coverage['numeric']}。最后一步按摘要交付。_vault/review.html")
        if warn:
            alerts=self._alerts(warn)
            print(f"{len(warn)} 项提醒"+("，详见 "+str(pack/"qa_report.md") if len(alerts)>4 else ""))
            for x in alerts[:4]:print(_brief(x,205))
        _,answers=self._answers(result)
        if answers:
            groups={}
            for where,a in answers:
                key=str(a.get("status","-"))
                val=a.get("value",a.get("answer"))
                groups.setdefault(key,[]).append((_id(a) or where)+("="+_brief(val,23) if val is not None else ""))
            for state,ids in list(groups.items())[:10]:
                print(f"{state} {len(ids)} "+_brief(" ".join(ids),190))
        return dict(summary, citations=len(rows), citation_warnings=len(warn))

    @staticmethod
    def _alerts(warn):
        unbound=[];out=[]
        for message in warn:
            if " 支持引文未见数值 " in message:
                q,rest=message.split(" 支持引文未见数值 ",1)
                unbound.append(q+"="+rest.split("，",1)[0])
            else:out.append(message)
        if unbound:
            out.append("原文未直接给出且未绑定复算，需核对算式和单位："+" ".join(unbound))
        return out

    def _qa_report(self, result, rows, warn):
        L = [f"# 问答与引用报告（evidence-vault {KB_VERSION} 自动生成）", "",
             f"- 案例：{self.case.get('case_id')}；result.json 自报状态：{result.get('status')}",
             f"- 引用 {len(rows)} 处，全部在所写文件的所写行逐字找到；涉及 {len({r['path'] for r in rows})} 个文件",
             f"- 登记条目 {len(self.registry)} 个，去重后重查 {len(self.searches)} 组检索词", ""]
        asked, answers = self._answers(result)
        if answers:
            L += ["## 逐题", ""]
        for where, a in answers:
            qid = _id(a) or where
            L.append(f"### {qid}　{asked.get(qid, '')}")
            for k in ("status", "value", "answer", "missing", "note"):
                if k in a and a[k] not in (None, "", []):
                    L.append(f"- {k}：{json.dumps(a[k], ensure_ascii=False) if not isinstance(a[k], str) else a[k]}")
            prev = None
            for r in rows:
                if not r["where"].startswith(where + "."):
                    continue
                if r.get("claim") and r["claim_index"] != prev:
                    prev = r["claim_index"]
                    L.append(f"- 论断 {prev+1}　{r['claim']}")
                tag = "引用" if r["role"] == "support" else f"未采用（{r['reason']}）"
                doc = f"{r['doc_id']}，{r['version_status']}" if r["doc_id"] and r["version_status"] else (r["doc_id"] or "管理依据或未登记")
                L.append(f"- {tag}：`{r['path']}` {r['position']} [{doc}]：「{r['quote']}」")
            L.append("")
        rest = [r for r in rows if not any(r["where"].startswith(k + ".") for k, _ in answers)]
        if rest:
            L += ["## 其他引用", ""] + [f"- {r['where']}：`{r['path']}` 第 {r['line']} 行：「{r['quote']}」" for r in rest] + [""]
        if self._traces:
            L += ["## 数值复算", ""]
            for tr in self._traces:
                key,i,_,j = tr["claim_at"]
                a = result[key][i]
                L.append(f"- {_id(a)}　{a['claims'][j]['text']}")
                for var, part in tr["parts"].items():
                    if "tables" in part:
                        for t in part["tables"]:L.append(f"  - {var} = {part['raw']}　{t['path']} {t['sheet'] or ''} 引文 {t['lines']}")
                        continue
                    target = f"　筛选 {part['selector']}，列 {part['column']}" if "selector" in part else ""
                    L.append(f"  - {var} = {part['raw']}　{part['path']} 行 {part['lines']}{target}")
            L.append("")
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
import argparse, hashlib, io, json, sys, zipfile, unicodedata
from pathlib import Path
HERE = Path(__file__).resolve().parent
# CALC_HELPERS
ap = argparse.ArgumentParser()
ap.add_argument("--input", default="/input")
args = ap.parse_args()
root, out = Path(args.input).resolve(), HERE.parent
squash = lambda s: " ".join(str(s).split())

def safe(base, name):
    p = base
    for part in name.split("/"):
        if part in ("", ".", "..") or ":" in part or "\\" in part:
            raise ValueError("invalid path")
        p = p / part
        if p.is_symlink():
            raise ValueError("symlink in " + name)
    return p

def compare(base, path, expected):
    try:
        f = safe(base, path)
        h = hashlib.sha256()
        with f.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                h.update(block)
        if h.hexdigest() != expected:
            bad.append(path + ": checksum changed")
    except (ValueError, OSError) as e:
        bad.append(path + ": " + str(e))

def load(name):
    try:
        return json.loads(safe(HERE, name).read_text(encoding="utf8"))
    except (ValueError, OSError) as e:
        print("PROBLEM", name, e)
        sys.exit(1)

def blob(loc):
    if loc["file"] not in allowed:
        raise ValueError("not in input inventory")
    data = safe(root, loc["file"]).read_bytes()
    for idx in loc["members"]:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read(z.infolist()[idx])
    return data

bad, n = [], 0
checksums = load("checksums.json")
if not isinstance(checksums, dict) or not {"result.json", "_vault/manifest.json", "_vault/citations.json"} <= checksums.keys():
    print("PROBLEM incomplete checksums")
    sys.exit(1)
for name, h in checksums.items():
    compare(out, name, h)
if any(b.startswith("_vault/manifest.json:") for b in bad):
    print("PROBLEM", bad)
    sys.exit(1)
manifest = load("manifest.json")
allowed = {o["path"]:o["sha256"] for o in manifest["controls"] + manifest["inputs"] if o.get("archive") is None}
for name in ("case.json", "task.md"):
    if name in allowed:
        compare(root, name, allowed[name])
        if any(b.startswith(name + ":") for b in bad):
            print("PROBLEM permissions may have changed", bad)
            sys.exit(1)
for name, h in allowed.items():
    if name not in ("case.json", "task.md"):
        compare(root, name, h)
evidence = load("citations.json")
cites = evidence["citations"]
proofs = evidence.get("calculations", [])
if "coverage" in evidence:
    user_result=json.loads((out/"result.json").read_text(encoding="utf8"))
    values=user_result.get("answers") or []
    numbered=[i for i,a in enumerate(values) if isinstance(a,dict) and type(a.get("value")) in (int,float)]
    bound={tr["answer_at"][1] for tr in proofs if tr["answer_at"][0]=="answers"}
    missing=[next((str(values[i][k]) for k in ("question_id","qid","id") if isinstance(values[i].get(k),(str,int))),None) or str(i) for i in numbered if i not in bound]
    if evidence["coverage"]!=dict(numeric=len(numbered),bound=len(set(numbered)&bound),unbound=missing):
        bad.append("numeric coverage differs")
proof_paths = {r["path"] for tr in proofs for p in tr["parts"].values() for r in (p.get("tables") or [p])}
sources = {}
verified_units = {}
verified_raw = {}
if not isinstance(cites, list):
    print("PROBLEM invalid citation matrix")
    sys.exit(1)
for c in cites:
    n += 1
    try:
        if not isinstance(c, dict) or c.get("path") not in {o["path"] for o in manifest["inputs"] + manifest["controls"]}:
            raise ValueError("unknown citation")
        if c["locator"]["file"] != c["path"].split("!/")[0]:
            raise ValueError("incorrect path mapping")
        prev=verified_raw.get(c["path"])
        if prev is None or c["path"] not in verified_units:
            raw=blob(c["locator"])
            prev=(c["locator"],hashlib.sha256(raw).hexdigest(),c["encoding"])
            verified_raw[c["path"]]=prev
        elif prev[0]!=c["locator"] or prev[2]!=c["encoding"]:
            raise ValueError("inconsistent source locator or encoding")
    except Exception as e:
        bad.append("citation %s: cannot open (%s)" % (n, e)); continue
    if prev[1] != c["sha256"]:
        bad.append("%s: SHA-256 differs from the citation" % c["path"]); continue
    enc = c["encoding"]
    try:
        if c["path"] not in verified_units:
            if enc in ("docx","pdf","xlsx"):
                verified_units[c["path"]]=read_units(raw,enc,c.get("pdf_engine"))
            else:
                decoded = raw.decode(enc.split("（")[0], errors="ignore" if "（" in enc else "strict")
                verified_units[c["path"]]=(decoded.splitlines(),None)
        lines,spots=verified_units[c["path"]]
        if type(c.get("line")) is not int or not 1<=c["line"]<=len(lines):
            raise ValueError("invalid ordinal")
        pos=spots[c["line"]-1] if spots else text_position(lines,c["line"])
        if c.get("position")!=pos:
            bad.append(c["path"]+": source position differs")
    except (ValueError,LookupError,TypeError) as error:
        bad.append(c["path"]+": cannot verify source: "+str(error))
        continue
    if c["path"] in proof_paths:
        sources[c["path"]] = lines
    if not (1 <= c["line"] <= len(lines)) or squash(c["quote"]) not in squash(lines[c["line"] - 1]):
        bad.append("%s line %s: quote not found there" % (c["path"], c["line"]))
editions=evidence.get("editions",[])
if editions and not bad:
    for j,entry in enumerate(editions):
        try:
            p=entry["path"]
            ls,positions=verified_units[p]
            if not any(c["path"]==p and c["sha256"]==entry["sha256"] for c in cites):
                raise ValueError("source digest mismatch")
            fields,data=extract(ls,positions,**entry["options"])
            if resolve_editions(fields,data,**entry["spec"])!=entry["decisions"]:
                raise ValueError("winner, prior version or cancellation changed")
        except Exception as exc:bad.append(f"edition {j+1}: {exc}")
    if not bad:print("replayed %d revision tables" % len(editions))
searches=evidence.get("searches",[])
if searches and not bad:
    # Recompute counts from the very same set of distinct, readable, authorised document units.
    norm=lambda s:"".join(unicodedata.normalize("NFKC",s).casefold().split())
    counts=[0 for query in searches]
    terms=[[norm(t) for t in q["terms"]] for q in searches]
    permitted={r["path"]:r["sha256"] for r in manifest["inputs"]+manifest["controls"]}
    seen=set()
    for record in evidence.get("search_scope",[]):
        path=record["path"]
        try:
            if path in ("case.json","task.md") or record["sha256"]!=permitted[path] or record["sha256"] in seen:
                raise ValueError("bad or duplicate search source")
            if record["locator"]["file"]!=path.split("!/")[0]:raise ValueError("bad search source locator")
            seen.add(record["sha256"])
            if path in verified_units:
                ls=verified_units[path][0]
            else:
                data=blob(record["locator"])
                if hashlib.sha256(data).hexdigest()!=record["sha256"]:raise ValueError("search input has changed")
                enc=record["encoding"]
                if enc in ("docx","xlsx","pdf"):
                    ls=read_units(data,enc,record.get("pdf_engine"))[0]
                else:
                    ls=data.decode(enc.split("（")[0],errors="ignore" if "（" in enc else "strict").splitlines()
            for s in ls:
                t=norm(s)
                for j,q in enumerate(searches):
                    counts[j]+=(any if q["mode"]=="any" else all)(w in t for w in terms[j])
        except Exception as exc:
            bad.append(f"{path}: cannot verify search scope ({exc})")
    for j,q in enumerate(searches):
        if q["texts_searched"]!=len(seen) or q["hits"]!=counts[j]:
            bad.append(f"search {j+1}: source count or hit count differs")
    if not bad:print("replayed %d searches on %d distinct texts" % (len(searches),len(seen)))
aligned=evidence.get("alignments",[])
if (aligned or proofs) and not bad:
    result = json.loads((out / "result.json").read_text(encoding="utf8"))
    metric_sources=dict(sources)
    for j,entry in enumerate(aligned):
        try:
            for part in entry["sources"]:
                name=part["path"]
                if part["sha256"]!=verified_raw[name][1]:raise ValueError("hash mismatch")
                if part["sheet"] is not None:
                    if verified_raw[name][2]!="xlsx":raise ValueError("workbook type mismatch")
                    if not isinstance(metric_sources.get(name),SheetBook):metric_sources[name]=SheetBook(*verified_units[name])
                else:metric_sources[name]=verified_units[name][0]
            verify_alignment(entry,metric_sources)
        except Exception as exc:bad.append(f"alignment {j+1}: {exc}")
    if aligned and not bad:print("replayed %d table comparisons"%len(aligned))
    for i,tr in enumerate(proofs):
        try:
            if tr.get("kind")=="metric":
                for part in (r for p in tr["parts"].values() for r in metric_inputs(p)):
                    name=part["path"]
                    if part.get("sha256")!=verified_raw[name][1]:raise ValueError("table hash mismatch")
                    if (part.get("sheet") or part.get("metric",{}).get("sheet")) and not isinstance(metric_sources[name],SheetBook):
                        if verified_raw[name][2]!="xlsx":raise ValueError("workbook type mismatch")
                        metric_sources[name]=SheetBook(*verified_units[name])
                recheck_metric(tr,result,metric_sources)
            else:recheck(tr,result,sources)
        except Exception as exc:
            bad.append("calculation %d: %s" % (i+1,exc))
    if proofs and not bad:
        print("recomputed %d calculations from source data" % len(proofs))
resolutions=evidence.get("decisions",[])
if resolutions and not bad:
    result=json.loads((out/"result.json").read_text(encoding="utf8"))
    for j,trace in enumerate(resolutions):
        try:check_decision(trace,result)
        except Exception as exc:bad.append("decision %d: %s" % (j+1,exc))
    if not bad:print("replayed %d scoped decisions" % len(resolutions))
files = len(manifest["outputs"])
for o in manifest["outputs"]:
    compare(out, o["path"], o["sha256"])
for b in bad:
    print("PROBLEM", b)
print("checked %d citations and %d delivered files: %s" % (n, files, "all good" if not bad else "%d problem(s)" % len(bad)))
sys.exit(1 if bad else 0)
'''


# ---------- command line ----------

def api(words):
    """Public API discovery without reading user files, constructing a KB or guessing signatures."""
    import inspect
    hints={
        "lines":"自动解码文本或 Office 引用单元，列表从 0 索引，引文从 1 编号。",
        "spot":"行号转为物理位置或 Sheet!A1。",
        "plan":"创建内存字典，默认有 case_id，按契约填齐后交 finish。",
        "catalog":"传行字典列表与 {id:状态}。返回 .paths[id] 路径列表，.index .issues .resolved。只 current 直接支持现行结论。",
        "table":"简单 CSV/TSV → 字符串字典列表。带引文用 rows。",
        "rows":"可迭代，t.columns 为列名。header 可用唯一列名列表跨批次找表头；r.n 是实际行号；r.refs() 取证。",
        "one":"按字典完整匹配，返回唯一行，零或多条报错。",
        "latest":"整数或 YYYY-MM-DD 最大版本。drop 仅作用于唯一最高行。返回 .kept .dropped .prior 和 .conflicts 并列组。",
        "row.refs":"返回引文列表。CSV/TSV 全物理行，xlsx 只含指定列可见静态格并带 cell。默认含表头。",
        "row":"唯一匹配的 CSV 表头和记录行引文列表。",
        "refs":"按路径或登记号，给 1 起行号或原文片段，返回引文列表。",
        "at":"xlsx 地址如 工作表!C3，取可见静态值的引文。地址另见 spot。",
        "cite":"单条引文含 path,line,quote,sha256,doc_id。按行号取整行或唯一原文。",
        "claim":"返回 {text,citations}。可混传多条引文和列表，展开一层。",
        "answer":"返回 {id,status,value,claims,rejected,missing}，按工单增删键；*claims 逐条展开。",
        "finish":"仅校验后交付。digits={'Q1':3} 只补零，先按题意舍入。默认另起进程复核，之后勿改 JSON。",
        "number":"引文内唯一的十进制字面值 → Reading。表格请用 cell。",
        "cell":"唯一原始值 .raw 字符串及 .citations 表头和行，不把空白当 0。",
        "group":"min/max/sum/mean/wmean。可设 window=(时间列,含起点,不含终点)，返回 .raw .winners .count .citations。",
        "series":"给出升序物理行号。支持 count sum mean sd lag1 median min max。返回 Reading，调用 calc 绑定到回答。",
        "measure":"每变量 (Reading,单位或同一行的单位 Reading)，四则运算并验证量纲，原样交 .claim 与 .value。",
        "calc":"变量直接传 Reading。只做四则运算，unit 为显示文字。保留 .value 与 .claim。",
        "decide":"同一事项按两种日期、作用域与优先级判版，.ids .relevant .missing .status .claim，规则字段见 ADVANCED.md。",
        "check_citations":"返回 (引用明细,错误,提醒)。已由 finish 自动执行。",
        "reject":"指明未采用的原文和原因。",
        "recover":"按摘要恢复，成功返回含 src 的记录，失败 None。",
        "allow":"明确允许额外来源，label 写入 doc_id。",
        "search":"每种内容检索一次，返回命中列表，条目含 path,line,text 等，打印默认只预览。",
        "write":"写附加文件，接受相对路径和对象。主结果用 finish。"}
    if not words:
        print("kb.py api 函数名…　"+" ".join(hints));return
    names=(w.split(".",1)[1] if w.startswith(("KB.","v.","Desk.")) else w for w in words)
    for name in dict.fromkeys(names):
        if name in ("KB","Desk"):
            print("KB() 或 Desk(台账路径)，默认 /input、/app/output、/app/work")
            continue
        if name not in hints:
            print("未知接口 "+name+"，用 kb.py api 查看目录");continue
        cls=(_records.Record if name=="row.refs" else _records.Records if name in ("one","latest") else KB)
        sig=str(inspect.signature(getattr(cls,name.split(".")[-1]))).replace("(self, ","(")
        print(name+sig+"　"+hints[name])

def main(argv=None):
    import argparse
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=["init", "api", "search", "verify", "changes", "facts", "seal", "demo"])
    a.add_argument("words", nargs="*")
    a.add_argument("--src", default="/input")
    a.add_argument("--out", default="/app/output")
    a.add_argument("--work", default="/app/work")
    a.add_argument("--skip", nargs="*")
    a.add_argument("--page", type=int, default=1)
    a.add_argument("--full", action="store_true")
    mode=a.add_mutually_exclusive_group()
    mode.add_argument("--materials",action="store_true",help="已读 task.md 与 case.json 后，仅展示材料")
    for extra in ("job","task","case"):mode.add_argument("--"+extra,action="store_true")
    a.add_argument("--desk",action="store_true",help=argparse.SUPPRESS)
    a.add_argument("--recalculate",action="store_true",help="仅 changes 使用，按原筛选及算式对同路径修订表做试算")
    ns = a.parse_args(argv)
    if ns.command=="api":
        api(ns.words)
        return 0
    if ns.command=="changes":
        from changes import compare
        need(len(ns.words)==1,"用法 kb.py changes 原交付目录 --src 新输入 --work 复核目录")
        report=compare(KB,ns.words[0],ns.src,ns.work,ns.skip,recalculate=ns.recalculate)
        print(f"核对 {report['questions_compared']} 题，建议复查 {len(report['review'])} 题。详见 {Path(ns.work)/'changes.md'}")
        return 0
    if ns.command in ("init", "facts"):
        try:
            merged, state, task = _bounds(ns.src, ns.work, ns.skip)
        except ValueError as exc:
            print("停止盘点。", exc)
            return 2
        if ns.command == "init" and not ns.full:
            from briefing import brief
            v = KB(ns.src, ns.out, ns.work, skip=ns.skip)
            if not (v.out / "result.json").exists() and v.case:
                v.draft()
                v._done = True  # the preview intentionally leaves a partial, not a crashed run
            if state is not None:
                save(v.work / "kb_scope.json",state)
            extra = [x for key, default in (("src", "/input"), ("out", "/app/output"), ("work", "/app/work"))
                     if getattr(ns, key) != default for x in ("--" + key, getattr(ns, key))]
            for option in ("materials","job","case","task","desk"):
                if getattr(ns,option):extra.append("--"+option)
            print(brief(v,task,ns.page,["python3",str(Path(__file__).resolve()),"init",*extra],ns.materials,
                        partial="task" if ns.task else "case" if ns.case else None,desk=ns.desk))
            return 0
        # optional expanded inventory and version-difference view
        page = facts(ns.src, ns.out, ns.work, skip=merged, page=ns.page, budget=90000)
        if state is not None:
            save(Path(ns.work) / "kb_scope.json", state)
        page = _preview(page, task if ns.page == 1 else "")
        main_part, footer, instructions = page.rpartition("\n\n")
        if footer and ("下一步" in instructions or "下一页" in instructions):
            extra = [x for key, default in (("src", "/input"), ("out", "/app/output"), ("work", "/app/work"))
                     if getattr(ns, key) != default for x in ("--" + key, getattr(ns, key))]
            cmd = shlex.join(["python3", str(Path(__file__).resolve()), "init", "--full", *extra, "--page"])
            instructions = instructions.replace(f"python3 {Path(_engine.__file__)} facts --page", cmd)
            instructions = instructions.replace("/app/work/run.py", str(Path(ns.work) / "run.py"))
            instructions = instructions.replace("（内容与这里相同，不必再读）", "（含解析预览）")
            page = main_part + footer + instructions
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
    opts = []
    if ns.command == "seal":
        merged, _, _ = _bounds(ns.src, ns.work, ns.skip)
        if merged is not None:
            opts = ["--skip", *merged]
    return _engine.main([ns.command, *ns.words, "--src", ns.src, "--out", ns.out, "--work", ns.work, *opts])


if __name__ == "__main__":
    sys.exit(main())
