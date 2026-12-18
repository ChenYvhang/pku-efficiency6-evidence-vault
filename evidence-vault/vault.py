"""archive-vault 12.0 — research file handoff: one-shot facts, content-hash matching, verified copies,
archive members, text in any common encoding, alias chains, audit trail. Python 3.9+, standard library only.

CLI (run from anywhere):
  python3 vault.py facts [--skip P..] [--page N]   case.json + every fact worth knowing before touching a file
  python3 vault.py seal                    only for a delivery made WITHOUT finish(): write the _vault/ evidence (result.json is not touched)
  python3 vault.py verify [OUTPUT_DIR]     re-hash a delivered library against _vault/manifest.json
  python3 vault.py demo [DIR]              build and check the bundled synthetic example
Library use: see SKILL.md.
"""
import atexit
import csv
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

VERSION = "12.0"
SEP = "!/"                       # <archive path>!/<member path>
HEX64 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
HEXP = re.compile(r"(?<![0-9a-zA-Z])[0-9a-fA-F]{8,63}(?![0-9a-zA-Z])")
RESTRICT_KEY = re.compile(r"restrict|forbid|deny|denied|no[_-]?(access|read)|private|off[_-]?limits|exclud|禁|无权|不可读", re.I)
RESTRICT_WORD = re.compile(r"禁读|不得(打开|读取)|无权(读取|访问)|未获授权|restricted|forbidden|do not (read|open)|no permission", re.I)
ROOT_KEY = re.compile(r"root|根目录", re.I)
PLACEHOLDERS = {"待定", "待补", "待补充", "待确认", "待填", "未知", "未定", "不详", "tbd", "tba", "n/a", "unknown", "todo"}
DONE_WORD = re.compile(r"^(complete|completed|done|success|ok|完成|已完成)$", re.I)


# ---------- small helpers ----------

def need(ok, message):
    if not ok:
        raise ValueError(message)


def one(items):
    """The single element of an iterable; error when there are none or several."""
    rows = list(items)
    need(len(rows) == 1, f"expected exactly one match, got {len(rows)}: {rows[:4]!r}")
    return rows[0]


def _texty(s):
    part = s[:4000]
    bad = sum(1 for c in part if (ord(c) < 32 and c not in "\t\n\r\f") or unicodedata.category(c) in ("Co", "Cn", "Cs"))
    return bad <= len(part) * 0.02


def _cjk(s):
    """Share of the non-ASCII characters that are CJK ideographs or CJK/full-width punctuation (1.0 if none)."""
    wide = [c for c in s if ord(c) > 127]
    hit = sum(1 for c in wide if 0x4E00 <= ord(c) <= 0x9FFF or 0x3000 <= ord(c) <= 0x303F or 0xFF00 <= ord(c) <= 0xFFEF
              or 0x3400 <= ord(c) <= 0x4DBF or 0x2010 <= ord(c) <= 0x2027)
    return hit / len(wide) if wide else 1.0


def decode(raw):
    """bytes -> (text, encoding). Understands BOMs, UTF-8, UTF-16 and GB18030 (GBK). (None, "binary") otherwise."""
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"),
                     (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            try:
                return raw.decode(enc), enc
            except UnicodeDecodeError:
                break
    if b"\x00" in raw[:8192]:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                s = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            if _texty(s) and "\x00" not in s:
                return s, enc
        return None, "binary"
    for enc in ("utf-8", "gb18030"):
        try:
            s = raw.decode(enc)
        except UnicodeDecodeError as e:
            if enc == "utf-8" and e.start >= max(1, len(raw) - 3) and "end of data" in e.reason:
                return raw[:e.start].decode("utf-8"), "utf-8（末尾残缺）"      # cut in the middle of a character
            continue
        # Sparse UTF-8 units such as μW, µm and cm² can also decode to plausible GBK ideographs.
        scientific = enc=="utf-8" and re.search(r"[µμ][a-zA-Z]|[A-Za-z][²³⁻]|°[CF]|[℃℉]|[−±]\d",s)
        latin_word = enc=="utf-8" and re.search(r"[a-zA-Z][\u00c0-\u024f][a-zA-Z]",s)
        if enc == "utf-8" and not scientific and not latin_word and _cjk(s) < 0.5:
            try:                                  # short GBK text can also be valid UTF-8; prefer the reading that is Chinese
                alt = raw.decode("gb18030")
                if _cjk(alt) >= 0.9 and _texty(alt):
                    return alt, "gb18030"
            except UnicodeDecodeError:
                pass
        if _texty(s):
            return s, enc
    return None, "binary"


def text(path):
    """Whole text of a file, whatever its encoding (UTF-8 with or without BOM, UTF-16, GBK)."""
    s, enc = decode(Path(path).read_bytes())
    need(s is not None, f"not a text file: {path}")
    return s


def read(path):
    """JSON file -> object."""
    return json.loads(text(path))


def guess_delimiter(path,heading):
    """Prefer explicit TSV, otherwise ignore separators inside quoted column names."""
    if str(path).lower().endswith(".tsv"):return "\t"
    visible=re.sub(r'"(?:[^"]|"")*"',"",heading)
    if "," in visible:return ","
    if "\t" in visible:return "\t"
    return ";" if ";" in visible else ","

def table(path, strict=True):
    """CSV/TSV -> list of dict rows. Any common encoding; leading `#` comment lines are skipped; cells and
    header are stripped of surrounding blanks. strict=False pads short rows instead of failing."""
    body = text(path).replace("\r\n", "\n").replace("\r", "\n")
    lines = body.split("\n")
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("#")):
        lines.pop(0)
    need(lines, f"empty table: {path}")
    rows = [r for r in csv.reader(io.StringIO("\n".join(lines), newline=""), delimiter=guess_delimiter(path,lines[0])) if r]
    cols = [c.strip() for c in rows[0]]
    need(all(cols) and len(cols) == len(set(cols)), f"check header: {path}")
    data = []
    for n, r in enumerate(rows[1:], 2):
        if len(r) != len(cols):
            need(not strict and len(r) < len(cols), f"ragged table (row {n} has {len(r)} cells, header {len(cols)}): {path}")
            r = r + [""] * (len(cols) - len(r))
        data.append({c: x.strip() for c, x in zip(cols, r)})
    return data


def _hash(f):
    h = hashlib.sha256()
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
    return h.hexdigest()


def sha(path):
    with open(path, "rb") as f:
        return _hash(f)


def digest(value):
    """Normalise a written SHA-256 (or a prefix of one): no blanks, lower case."""
    return re.sub(r"\s+", "", str(value)).lower()


def _plain(obj):
    if isinstance(obj, (set, frozenset)):
        return sorted(obj, key=str)
    if isinstance(obj, (Path, PurePosixPath)):
        return obj.as_posix()
    if isinstance(obj, tuple):
        return list(obj)
    raise TypeError(f"not JSON serializable: {type(obj).__name__}")


def _json(obj, indent=2):
    return json.dumps(obj, ensure_ascii=False, indent=indent, allow_nan=False, default=_plain) + "\n"


def _atomic(path, raw):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    need(not p.is_symlink() and not p.is_dir(), f"not a plain file target: {p}")
    if p.is_file() and p.read_bytes() == raw:
        return
    fd, name = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(name, p)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path, obj):
    """Atomic JSON write."""
    _atomic(path, _json(obj).encode())


def fields(path, lines=False, space=True):
    """Labeled lines of a text file -> {label: value}. Understands `标题：值`, `key: value`, `# 标签：值`,
    `key = {value}`, `标签 值` (blank-separated; only on lines of at most 30 characters without a full stop whose
    label does not start with a digit, so that prose is not read as a field; switch off with space=False) and a first markdown heading (label "#").
    lines=True gives {label: (value, line_no)} so every metadata value keeps its origin.
    Missing labels are simply absent: never guess them."""
    return _fields(text(path), lines, space)


def _fields(body, lines=False, space=True):
    found = {}
    for n, s in enumerate(body.splitlines(), 1):
        m = re.match(r"^\s*(?:#+|%+|//|;)?\s*[-*]?\s*([^\s:：=#|,{}][^:：=|{}]{0,40}?)\s*(?:[:：]|=)\s*(.*?)\s*,?\s*$", s)
        if m and not re.match(r"^\s*#+\s+[^:：=]*$", s):
            value = m[2].strip()
            if len(value) > 1 and value[0] in "{\"'" and value[-1] in "}\"'":
                value = value[1:-1].strip()
            found.setdefault(m[1].strip(), (value, n))
            continue
        m = re.match(r"^\s*#+\s+(.+?)\s*$", s)
        if m:
            found.setdefault("#", (m[1], n))
            continue
        m = space and len(s.strip()) <= 30 and "。" not in s and re.match(r"^\s*([^\s:：=#|,，。{}\d][^\s:：=#|,，。{}]{0,11})[ \t　]+(\S.*?)\s*$", s)
        if m:
            found.setdefault(m[1], (m[2], n))
    return found if lines else {k: v for k, (v, _) in found.items()}


def bib(path):
    """BibTeX file -> list of {key, type, field...} (lower-case field names)."""
    out = []
    for kind, key, body in re.findall(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)\n\}", text(path).replace("\r\n", "\n"), re.S):
        row = dict(key=key, type=kind.lower())
        for name, value in re.findall(r"(\w+)\s*=\s*(\{.*?\}|\".*?\"|[^,\n]+)\s*,?\s*(?:\n|$)", body, re.S):
            row[name.lower()] = re.sub(r"\s+", " ", value.strip().strip("{}\"")).strip()
        out.append(row)
    return out


def locate(path, pattern):
    """The single line matching a regex -> (1-based line number, whole line, match). For evidence."""
    return one((n, s, m) for n, s in enumerate(text(path).splitlines(), 1) if (m := re.search(pattern, s)))


def diff(a, b):
    """Line differences between two text versions -> [{a_line, b_line, before, after}] (None = absent)."""
    x, y = text(a).splitlines(), text(b).splitlines()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            i, j = i1 + k, j1 + k
            out.append(dict(a_line=i + 1 if i < i2 else None, b_line=j + 1 if j < j2 else None,
                            before=x[i] if i < i2 else None, after=y[j] if j < j2 else None))
    return out


def resolve(pairs, targets):
    """Follow name -> name -> ... chains until a value in `targets` is reached.
    pairs: [(name, points_to)] or {name: points_to}. targets: the set (or dict keys) of valid end points.
    Returns (resolved {name: target}, issues {name: "cycle" | "dangling"}). Every name gets exactly one verdict."""
    step = dict(pairs)
    good, bad = {}, {}
    for name in step:
        seen, cur = [], name
        while True:
            if cur in targets:
                good[name] = cur
                break
            if cur in seen:
                bad[name] = "cycle"
                break
            seen.append(cur)
            if cur not in step:
                bad[name] = "dangling"
                break
            cur = step[cur]
    return good, bad


def reverse(rows, labels=(), *, key="id", sources="sources", tags="tags", multi=False):
    """rows: [{id, sources:[names or paths], tags:[words]}], labels: [(extra alias, id)] or {alias: id}
    -> {"aliases": {name: id}, "tags": {word: [ids]}}. With multi=True every alias maps to a list of ids.
    Unknown ids, blank names and (unless multi) one alias for two ids are errors."""
    links, index, ids = {}, defaultdict(list), set()

    def bind(s, k):
        need(k in ids and isinstance(s, str) and s.strip(), f"unknown id or blank alias: {s!r} -> {k!r}")
        if multi:
            group = links.setdefault(s, [])
            if k not in group:
                group.append(k)
        else:
            need(links.setdefault(s, k) == k, f"ambiguous alias: {s!r}")

    for r in rows:
        k = r[key]
        need(k not in ids and k is not None and str(k).strip(), "missing or duplicate id")
        ids.add(k)
        names, words = r.get(sources) or [], r.get(tags) or []
        need(not isinstance(names, str) and not isinstance(words, str), "pass lists of paths and keywords")
        for p in names:
            bind(p, k)
        for word in dict.fromkeys(words):
            need(isinstance(word, str) and word.strip(), "blank keyword")
            index[word].append(k)
    for name, k in (labels.items() if isinstance(labels, dict) else labels):
        bind(name, k)
    return dict(aliases=links, tags=dict(index))


def _rel(name):
    name = str(name)
    need(not any(c in name for c in ("\\", ":", "\0")) and
         all(p not in ("", ".", "..") for p in name.split("/")), f"unsafe relative path: {name!r}")
    return name


def place(template, **parts):
    """Fill a folder layout such as "library/<类别>/<doc_id>/<源文件名>" or "library/{type}/{id}".
    Each <name> or {name} becomes parts[name]. A placeholder without a value, an empty value or a value holding a
    path separator is an error: a target folder is never guessed. Returns the relative output path."""
    def sub(m):
        k = m.group(1) or m.group(2)
        need(k in parts, f"layout needs a value for <{k}>")
        val = str(parts[k]).strip()
        need(val and val not in (".", "..") and not any(c in val for c in "/\\\0"), f"unusable value for <{k}>: {val!r}")
        return val
    return _rel(re.sub(r"<([^<>/]+)>|\{([^{}/]+)\}", sub, str(template)))


def _path(base, name):
    p = base
    for part in _rel(name).split("/"):
        p = p / part
        need(not p.is_symlink(), f"link: {name}")
    return p


def _key(s):
    return unicodedata.normalize("NFC", s).casefold()


def _scope(s):
    s = str(s).replace("\\", "/")
    for head in ("/input/", "input/"):
        if s.startswith(head):
            s = s[len(head):]
    while s.startswith("./"):
        s = s[2:]
    return s.rstrip("/")


def _under(rel, roots):
    return any(rel == k or rel.startswith(k + "/") or rel.startswith(k + SEP) for k in roots)


def _hidden(rel):
    return any(part.startswith(".") for part in rel.replace(SEP, "/").split("/"))


def _zipname(info):
    """Readable member name. Archives made on Chinese Windows store GBK bytes without the UTF-8 flag, which
    zipfile shows as cp437 garbage; undo that."""
    if info.flag_bits & 0x800:
        return info.filename, "utf-8"
    try:
        raw = info.filename.encode("cp437")
    except UnicodeEncodeError:
        return info.filename, "utf-8"
    if all(b < 128 for b in raw):
        return info.filename, "ascii"
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return info.filename, "cp437"


def _copy(src, dst, expected):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as f:
        g = dst.open("xb")
        own = os.fstat(g.fileno())
        try:
            with g:
                shutil.copyfileobj(f, g, 1 << 20)
            need(sha(dst) == expected, f"readback mismatch: {dst}")
        except Exception:
            if not dst.is_symlink() and dst.exists() and os.path.samestat(own, dst.stat()):
                dst.unlink()
            raise


def scope(src, case):
    """What case.json itself says about scope: paths that must not be opened, files that are evidence
    (registers, notices) rather than material, and material roots. Purely from key names and existing paths."""
    src = Path(src)
    skip, control, roots, written = {}, [], [], {}

    def strings(obj):
        if isinstance(obj, str):
            yield obj
        elif isinstance(obj, list):
            for x in obj:
                yield from strings(x)
        elif isinstance(obj, dict):
            named = [obj[k] for k in ("path", "dir", "directory", "file") if isinstance(obj.get(k), str)]
            yield from (named or [s for x in obj.values() for s in strings(x)])

    def walk(obj, key=""):
        if isinstance(obj, dict):
            for k, val in obj.items():
                if k in ("output_contract", "outputContract", "output_schema", "outputSchema", "result_schema", "contract"):
                    continue
                if RESTRICT_KEY.search(str(k)):
                    for raw in strings(val):
                        s = _scope(raw)
                        if s and len(s) < 300 and "\n" not in s:
                            skip.setdefault(s, str(k))
                            written.setdefault(s, raw)
                else:
                    walk(val, str(k))
        elif isinstance(obj, list):
            for x in obj:
                walk(x, key)
        elif isinstance(obj, str) and obj.strip() and len(obj) < 300 and "\n" not in obj:
            s = _scope(obj.strip())
            try:
                target = _path(src, s)
            except ValueError:
                return
            if target.is_file() and s not in control:
                control.append(s)
            elif target.is_dir() and ROOT_KEY.search(key) and s not in roots:
                roots.append(s)

    walk(case)
    return dict(skip=skip, control=[c for c in control if not _under(c, skip)], roots=roots, written=written)


# ---------- the vault ----------

class Vault:
    """Read-only inventory of an input tree (archive members included) plus verified, logged copies into an
    output tree. Scope comes from case.json unless given:

    skip    paths that must not be opened at all; they are listed, never read
    control files read as evidence (registers, notices) but not material
    only    material roots; files outside are listed by name only
    """

    def __init__(self, src="/input", out="/app/output", work="/app/work", *, only=None, skip=None, control=None,
                 casefile=None):
        self.src, self.out, self.work = roots = [Path(p).resolve() for p in (src, out, work)]
        self.shown = dict(out=str(out), work=str(work))      # as the caller wrote them, for messages
        for a in roots:
            for b in roots:
                if a is not b:
                    need(a != b and a not in b.parents, "input, output and work must be separate directories")
        need(self.src.is_dir(), "input root missing")
        for arg in (only, skip, control):
            need(arg is None or isinstance(arg, (list, tuple)), "only, skip and control take lists of relative paths")
        self.casefile = Path(casefile) if casefile else self.src / "case.json"
        try:
            self.case = read(self.casefile) if not self.casefile.is_symlink() and self.casefile.is_file() else {}
        except (ValueError, OSError):
            self.case = {}
        self.case = self.case if isinstance(self.case, dict) else {}
        self._casehash = sha(self.casefile) if self.case else None
        auto = scope(self.src, self.case)
        self.skip_why = dict(auto["skip"]) if skip is None else {_scope(x): "skip argument" for x in skip}
        self.skip = sorted(k for k in self.skip_why if k)
        spelled = dict(auto.get("written", {})) if skip is None else {_scope(x): str(x) for x in skip}
        ctl = {_scope(x) for x in (auto["control"] if control is None else control)}
        self.only = sorted({_scope(x) for x in (auto["roots"] if only is None else only)} - {""})
        self.files, self.controls, self.groups, self.dirs = {}, {}, defaultdict(list), []
        self.errors, self.skipped, self.outside, self.archives = [], [], [], {}
        self.ops, self.recovered, self.unrecovered, self.notes, self.artifacts = [], [], [], [], {}
        self._members, self._made, self._used = {}, {}, {}
        self._draft, self._done, self._crash = None, False, None
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        state = self.work / "vault_state.json"
        try:
            self._owned = read(state).get("owned", {}) if state.is_file() else {}
        except (ValueError, OSError):
            self._owned = {}
        (self.work / "vault_copies.log").unlink(missing_ok=True)

        def record(path, rel):
            st = path.stat()
            h = sha(path)
            need(st.st_mtime_ns == path.stat().st_mtime_ns, "changed while reading")
            return dict(sha256=h, bytes=st.st_size, mode=oct(st.st_mode & 0o7777), depth=rel.count("/") + 1,
                        zip=None, hidden=_hidden(rel))

        def walk(path):
            rel = path.relative_to(self.src).as_posix()
            if rel != "." and _under(rel, self.skip):
                self.skipped.append(dict(path=rel, declared=spelled.get(rel, rel),
                                         reason=f"声明为禁读/不在授权范围（{self.skip_why.get(rel, 'skip')}）：未打开"))
                return
            try:
                need(not path.is_symlink(), "symbolic link")
                if path.is_dir():
                    if rel != ".":
                        self.dirs.append(rel)
                    for p in sorted(path.iterdir()):
                        walk(p)
                    return
                need(path.is_file(), "not a regular file")
                if _under(rel, ctl) or rel in ("case.json", "task.md"):
                    self.controls[rel] = record(path, rel)
                elif self.only and not _under(rel, self.only):
                    self.outside.append(dict(path=rel, bytes=path.stat().st_size))
                else:
                    self.files[rel] = rec = record(path, rel)
                    self.groups[rec["sha256"]].append(rel)
                    if rel.lower().endswith(".zip") and zipfile.is_zipfile(path):
                        self._expand(rel, path, 1)
            except (OSError, ValueError) as e:
                self.errors.append(dict(path=rel, reason=f"{type(e).__name__}: {e}"))

        walk(self.src)
        seen = set(self.files) | set(self.dirs) | set(self.controls) | {e["path"] for e in self.errors} | \
            {s["path"] for s in self.skipped}
        for k in self.skip:
            if k not in seen:
                self.skipped.append(dict(path=k, declared=spelled.get(k, k), reason="声明为禁读，输入中没有这个路径"))
        for k in sorted(set(self.only) | ctl):
            if k not in seen:
                self.errors.append(dict(path=k, reason="named in only/control but not found"))
        self.names = defaultdict(list)
        for p in self.files:
            self.names[p.rsplit("/", 1)[-1]].append(p)

    place, resolve, digest = staticmethod(place), staticmethod(resolve), staticmethod(digest)

    def _expand(self, rel, blob, depth):
        try:
            z = zipfile.ZipFile(blob if isinstance(blob, Path) else io.BytesIO(blob))
        except (zipfile.BadZipFile, OSError) as e:
            self.errors.append(dict(path=rel, reason=f"压缩包无法打开，未展开：{e}"))
            return
        with z:
            infos = z.infolist()
            if len(infos) > 5000 or sum(i.file_size for i in infos) > 512 << 20:
                self.errors.append(dict(path=rel, reason="压缩包成员过多或过大（>5000 个或 >512 MB），未展开"))
                return
            encs = Counter()
            for idx, info in enumerate(infos):
                if info.is_dir():
                    continue
                name, enc = _zipname(info)
                encs[enc] += 1
                name = name.replace("\\", "/").lstrip("/")
                vp, n = rel + SEP + name, 2
                while vp in self.files:
                    vp, n = f"{rel}{SEP}{name}#{n}", n + 1
                if _under(vp, self.skip):
                    self.skipped.append(dict(path=vp, declared=vp, reason="声明为禁读：未打开"))
                    continue
                try:
                    with z.open(info) as f:
                        h = _hash(f)
                except Exception as e:      # encrypted or damaged member
                    self.errors.append(dict(path=vp, reason=f"成员读取失败：{type(e).__name__}: {e}"))
                    continue
                self.files[vp] = dict(sha256=h, bytes=info.file_size, mode=None, depth=vp.replace(SEP, "/").count("/") + 1,
                                      zip=rel, hidden=_hidden(name))
                self.groups[h].append(vp)
                self._members[vp] = (rel, idx)
                if depth < 3 and name.lower().endswith(".zip") and info.file_size <= 64 << 20:
                    inner = z.read(info)
                    if zipfile.is_zipfile(io.BytesIO(inner)):
                        self._expand(vp, inner, depth + 1)
            self.archives[rel] = dict(members=sum(encs.values()), name_encoding=dict(encs))

    # ----- reading -----

    def _in(self, name):
        name = _scope(name)
        need(name in self.files or name in self.controls, f"outside inventory (not listed, or declared off-limits): {name}")
        return name

    def blob(self, name):
        """Bytes of an inventoried file or archive member."""
        name = self._in(name)
        if name in self._members:
            holder, idx = self._members[name]
            data = self.blob(holder) if holder in self._members else _path(self.src, holder)
            with zipfile.ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data) as z:
                return z.read(z.infolist()[idx])
        return _path(self.src, name).read_bytes()

    def source(self, name):
        """A real Path for an inventoried file. Archive members are extracted once into the work folder."""
        name = self._in(name)
        if name not in self._members:
            return _path(self.src, name)
        h = self.files[name]["sha256"]
        f = self.work / "_members" / h[:16] / (name.rsplit("/", 1)[-1].replace("\\", "_") or "member")
        if not f.is_file() or sha(f) != h:
            _atomic(f, self.blob(name))
        return f

    def text(self, name):
        return text(self.source(name))

    def table(self, name, strict=True):
        return table(self.source(name), strict)

    def fields(self, name, lines=False, space=True):
        return fields(self.source(name), lines, space)

    def bib(self, name):
        return bib(self.source(name))

    def diff(self, a, b):
        return diff(self.source(a), self.source(b))

    def encoding(self, name):
        return decode(self.blob(name))[1]

    def grep(self, term, paths=None, regex=False):
        """Literal (or regex) search in decoded text. -> {path: [(line_no, line), ...]} for files with a hit.
        paths defaults to every material file and member; binary files are skipped."""
        need(isinstance(term, str) and term, "empty query")
        test = re.compile(term).search if regex else (lambda s: term in s)
        out, cache = {}, {}
        for p in ([self._in(x) for x in paths] if paths is not None else self.files):
            h = (self.files.get(p) or self.controls[p])["sha256"]
            if h not in cache:
                body = decode(self.blob(p))[0] if (self.files.get(p) or self.controls[p])["bytes"] <= 8 << 20 else None
                cache[h] = [(n, s) for n, s in enumerate(body.splitlines(), 1) if test(s)] if body is not None else []
            if cache[h]:
                out[p] = cache[h]
        return out

    def find(self, value):
        """Input paths (members included) whose SHA-256 equals `value`, or starts with it when a prefix of at
        least 6 hex digits is given. Case and blanks in `value` do not matter. Plain files come first."""
        d = digest(value)
        need(re.fullmatch(r"[0-9a-f]{6,64}", d), f"not a SHA-256 or a prefix of one: {value!r}")
        found = self.groups.get(d, []) if len(d) == 64 else [p for h, ps in self.groups.items() if h.startswith(d) for p in ps]
        return sorted(found, key=lambda p: (SEP in p, self.files[p]["hidden"], len(p), p))

    def inventory(self):
        """[{path, sha256, bytes}] for every material path, archive members included."""
        return [dict(path=p, sha256=r["sha256"], bytes=r["bytes"]) for p, r in self.files.items()]

    def duplicates(self):
        """[{sha256, paths}] for every group of byte-identical paths."""
        return [dict(sha256=h, paths=sorted(ps)) for h, ps in self.groups.items() if len(ps) > 1]

    def same_names(self):
        """[{name, paths}] for every file name that carries more than one content."""
        return [dict(name=k, paths=sorted(ps)) for k, ps in self.names.items()
                if len({self.files[p]["sha256"] for p in ps}) > 1]

    def versions(self, floor=0.5, limit=12):
        """Different text contents that look like versions of one document, most alike first:
        [{a, b, similarity, cut, changes: [{a_line, b_line, before, after}]}]. a and b are one path per content.
        cut is "a" or "b" when that text is only the beginning of the other one (an interrupted copy, not a version).
        Which one supersedes the other is NOT decided here: that comes from the administrative record."""
        texts = {}
        for h, ps in self.groups.items():
            if len(texts) >= 60:
                break
            if self.files[ps[0]]["bytes"] <= 200000:
                body = decode(self.blob(ps[0]))[0]
                if body and len(body) <= 20000:
                    texts[h] = body.replace("\r\n", "\n").lstrip("\ufeff").splitlines()
        pairs, hs = [], list(texts)
        for i, a in enumerate(hs):
            for b in hs[i + 1:]:
                if texts[a] == texts[b]:
                    continue
                x, y = texts[a], texts[b]
                short, full, side = (x, y, "a") if len(x) <= len(y) else (y, x, "b")
                cut = side if short and short[:-1] == full[:len(short) - 1] and full[len(short) - 1].startswith(short[-1]) else None
                ratio = difflib.SequenceMatcher(None, x, y, autojunk=False).ratio()
                if ratio >= floor or cut:
                    pairs.append((ratio, a, b, cut))
        out = []
        for ratio, a, b, cut in sorted(pairs, reverse=True)[:limit]:
            x, y, changes = texts[a], texts[b], []
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
                if op != "equal" and not cut:
                    for k in range(max(i2 - i1, j2 - j1)):
                        i, j = i1 + k, j1 + k
                        changes.append(dict(a_line=i + 1 if i < i2 else None, b_line=j + 1 if j < j2 else None,
                                            before=x[i] if i < i2 else None, after=y[j] if j < j2 else None))
            out.append(dict(a=self.groups[a][0], b=self.groups[b][0], similarity=round(ratio, 2), cut=cut, changes=changes))
        return out

    def _spec(self):
        """The output contract as the case states it, under any of the usual key names; None when there is none."""
        homes = [self.case] + [self.case[k] for k in ("task", "output", "outputs", "deliverables") if isinstance(self.case.get(k), dict)]
        for home in homes:
            for word in ("output_contract", "outputContract", "output_schema", "outputSchema", "result_schema", "contract"):
                if isinstance(home.get(word), (dict, list)):
                    return home[word]
        return None

    def case_digests(self):
        """Every SHA-256 written in case.json with the inputs that have it: [{where, sha256, matches: [paths]}]."""
        out = []
        for where, _tag, val in _case_digests(self.case):
            h = digest(val)
            if re.fullmatch(r"[0-9a-f]{64}", h) and not any(d["sha256"] == h and d["where"] == where for d in out):
                out.append(dict(where=where, sha256=h, matches=self.find(h)))
        return out

    def contract(self):
        """(result.json field names, other deliverables named by the case's output contract).
        Understood shapes: {field: description}; {"result.json": {...}, "other.json": ..., "dir/": ...};
        JSON Schema (properties / required); {"fields": [...] or {...}}; a list of names or of {"name": ...}.
        Anything else gives ([], []): no field is then expected, and none is invented."""
        spec = top = self._spec()
        extra = []
        if isinstance(spec, dict) and "result.json" not in spec:
            inner = [v for v in spec.values() if isinstance(v, dict) and "result.json" in v]
            if len(inner) == 1:
                spec = inner[0]
        if isinstance(spec, dict) and "result.json" in spec:
            extra = [k for k in spec if k != "result.json" and isinstance(k, str)]
            spec = spec["result.json"]
        elif isinstance(top, dict):
            for word in ("result_fields", "result", "result_json"):
                if isinstance(top.get(word), (dict, list)):
                    spec = top[word]
                    break
        if isinstance(spec, dict):
            for word in ("properties", "fields", "required_fields", "required"):
                if isinstance(spec.get(word), (dict, list)):
                    spec = spec[word]
                    break
        names = []
        if isinstance(spec, (list, dict)):
            for k in spec:
                k = k if isinstance(k, str) else (k.get("name", k.get("field", k.get("key"))) if isinstance(k, dict) else None)
                if isinstance(k, str) and k.strip() and not k.startswith("$") and k not in ("additionalProperties", "schema_version") \
                        and not k.endswith((".json", ".jsonl", "/", ".csv", ".tsv", ".md", ".txt")) and k not in names:
                    names.append(k)
        return names, extra

    def draft(self, **values):
        """Result skeleton: case_id plus every contract field (None until filled). Saved at once as an honest
        partial, and saved again automatically if the script stops before finish()."""
        result = {}
        if "case_id" in self.case:
            result["case_id"] = self.case["case_id"]
        for k in self.contract()[0]:
            result.setdefault(k, None)
        result.update(values)
        self._draft = result
        self._save_partial(["draft only: run has not reached finish()"])
        if not getattr(sys, "_vault_hooked", False):
            sys._vault_hooked = True
            previous = sys.excepthook

            def hook(kind, exc, tb):
                self._crash = f"{kind.__name__}: {exc}"
                previous(kind, exc, tb)
            sys.excepthook = hook
        atexit.register(self._guard)
        return result

    def _guard(self):
        if self._draft is not None and not self._done:
            self._save_partial(["run stopped before finish(): " + (self._crash or "no finish() call")])

    def _partial_word(self):
        blob = json.dumps(self._spec() or "", ensure_ascii=False, default=str)
        m = re.search(r"\b(partial|incomplete)\b|部分完成|未完成", blob, re.I)
        return m.group(0) if m else "partial"

    def _save_partial(self, problems):
        result = dict(self._draft)
        if "status" in result or "status" in self.contract()[0]:
            result["status"] = self._partial_word()
        save(self.out / "result.json", result)
        save(self.out / "_vault/audit.json", self._audit(problems))

    # ----- writing -----

    def _target(self, path):
        path = str(path).replace("\\", "/")
        for head in ("/app/output/", str(self.out).replace("\\", "/") + "/"):
            if path.startswith(head):
                path = path[len(head):]
        path = _rel(path.rstrip("/"))
        k = _key(path)
        need(k != "result.json" and not k.startswith("_vault/"), f"reserved name: {path}")
        return path, k

    def _place(self, src, name, expected):
        """Copy src to output name. Equal bytes already there: verified. A stale file this tool wrote in an
        earlier run: replaced. Anything else there: conflict (never overwritten)."""
        dst = _path(self.out, name)
        if dst.exists():
            need(dst.is_file() and dst.stat().st_nlink == 1 and not dst.samefile(src), f"occupied: {name}")
            actual = sha(dst)
            if actual == expected:
                return "verified"
            need(self._owned.get(name) == actual,
                 f"conflict: {name} already holds different bytes that this tool did not write; kept untouched. "
                 "Choose another target or remove the foreign file, then rerun.")
            dst.unlink()
            _copy(src, dst, expected)
            return "replaced"
        _copy(src, dst, expected)
        return "written"

    def copy(self, source, dest, op="copy"):
        """Copy one input path (plain file or archive member) to dest, relative to the output folder.
        Bytes are never changed; the result is read back and its SHA-256 checked. Two different contents for
        one dest is an error (nothing is overwritten). Returns {op, src, dst, sha256, bytes}; also kept in v.ops."""
        source = _scope(source)
        need(source in self.files, f"not a material path in the inventory: {source}")
        dest, k = self._target(dest)
        rec = self.files[source]
        h = rec["sha256"]
        if k in self._used:
            need(self._used[k] == h, f"two different contents for one target, nothing overwritten: {dest}")
            return dict(op=op, src=source, dst=dest, sha256=h, bytes=rec["bytes"])
        for other in self._used:
            need(not other.startswith(k + "/") and not k.startswith(other + "/"), f"a target is also used as a folder: {dest}")
        src = self.source(source)
        need(sha(src) == h, "source changed: " + source)
        wrote = self._place(src, dest, h)
        self._used[k] = self._made[dest] = h
        row = dict(op=op, src=source, dst=dest, sha256=h, bytes=rec["bytes"])
        self.ops.append(row)
        with _path(self.work, "vault_copies.log").open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(row, write=wrote), ensure_ascii=False) + "\n")
        return dict(row)

    def recover(self, checksum, dest):
        """Find an input with this full SHA-256 and copy it to dest. Returns the copy row, or None when no
        permitted input has that digest: the miss is recorded and nothing is substituted."""
        h = digest(checksum)
        need(re.fullmatch(r"[0-9a-f]{64}", h), f"recover needs a full SHA-256: {checksum!r}")
        found = self.find(h)
        if not found:
            self.unrecovered.append(dict(sha256=h, target=self._target(dest)[0], status="not_found",
                                         reason="no permitted input file or archive member has this digest"))
            return None
        row = self.copy(found[0], dest, op="restore")
        self.recovered.append(row)
        return row

    def note(self, message):
        """Record an uncertainty or limit; it is reported in _vault/audit.json and the hand-over sheet."""
        self.notes.append(str(message))

    def write(self, name, obj):
        """Write a deliverable (.json, .jsonl, .csv/.tsv from a list of dicts, or text) and return it re-read."""
        name, k = self._target(name)
        need(k not in self._used, f"already used as a copy target: {name}")
        p = _path(self.out, name)
        ext = p.suffix.lower()
        if isinstance(obj, str):
            raw, load = obj.encode(), lambda f: f.read_bytes().decode()
        elif ext in (".csv", ".tsv"):
            need(obj and all(r.keys() == obj[0].keys() for r in obj), "table rows need identical columns")
            buf = io.StringIO(newline="")
            w = csv.DictWriter(buf, fieldnames=list(obj[0]), delimiter="\t" if ext == ".tsv" else ",", lineterminator="\n")
            w.writeheader()
            w.writerows(obj)
            raw, load = buf.getvalue().encode(), table
        elif ext == ".jsonl":
            raw = "".join(json.dumps(r, ensure_ascii=False, allow_nan=False, default=_plain) + "\n" for r in obj).encode()
            load = lambda f: [json.loads(s) for s in f.read_text(encoding="utf8").splitlines()]
        else:
            raw, load = _json(obj).encode(), read
        _atomic(p, raw)
        self.artifacts[name] = hashlib.sha256(raw).hexdigest()
        return load(p)

    def pack(self, name, members):
        """ZIP archive of copied objects. members: {name inside the archive: output path made by copy()}.
        Member names are stored as UTF-8; every member is read back and compared."""
        name, k = self._target(name)
        need(members and all(d in self._made for d in members.values()), "pack only takes paths made by copy()")
        need(len({_key(_rel(m)) for m in members}) == len(members), "portable ZIP name collision")
        fd, tmp = tempfile.mkstemp(dir=self.work)
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w") as z:
                for m, d in sorted(members.items()):
                    info = zipfile.ZipInfo(m, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o100644 << 16
                    with _path(self.out, d).open("rb") as f, z.open(info, "w", force_zip64=True) as g:
                        shutil.copyfileobj(f, g, 1 << 20)
            with zipfile.ZipFile(tmp) as z:
                for m, d in members.items():
                    with z.open(m) as f:
                        need(_hash(f) == self._made[d], "ZIP readback differs: " + m)
            raw = Path(tmp).read_bytes()
        finally:
            Path(tmp).unlink(missing_ok=True)
        _atomic(_path(self.out, name), raw)
        self.artifacts[name] = hashlib.sha256(raw).hexdigest()
        return self.artifacts[name]

    # ----- closing -----

    def _outputs(self):
        rows = []
        for p in sorted(self.out.rglob("*")):
            rel = p.relative_to(self.out).as_posix()
            if rel == "result.json" or rel.startswith("_vault/") or p.is_dir():
                continue
            if p.is_symlink() or not p.is_file():
                rows.append(dict(path=rel, sha256=None, bytes=None, origin=[], kind="link"))
                continue
            h = sha(p)
            origin = sorted(self.groups.get(h, []))
            kind = "copy" if rel in self._made or (origin and rel not in self.artifacts and p.stat().st_size) else "deliverable"
            rows.append(dict(path=rel, sha256=h, bytes=p.stat().st_size, origin=origin[:20], kind=kind))
        return rows

    def _audit(self, problems, outputs=None):
        outputs = outputs if outputs is not None else []
        stored = {o["sha256"] for o in outputs if o["kind"] == "copy"}
        loose = [p for p, r in self.files.items() if r["sha256"] not in stored]
        return dict(
            tool=f"archive-vault {VERSION}",
            complete=not problems,
            problems=list(problems),
            scope=dict(material_roots=self.only, not_opened=self.skip, controls=sorted(self.controls)),
            counts=dict(input_paths=len(self.files), distinct_contents=len(self.groups),
                        archive_members=len(self._members), hidden_paths=sum(r["hidden"] for r in self.files.values()),
                        duplicate_groups=sum(len(ps) > 1 for ps in self.groups.values()),
                        copies_in_output=sum(o["kind"] == "copy" for o in outputs),
                        other_deliverables=sum(o["kind"] == "deliverable" for o in outputs),
                        input_paths_without_copy=len(loose), not_opened=len(self.skipped), read_errors=len(self.errors),
                        recovered=len(self.recovered), not_recovered=len(self.unrecovered)),
            coverage=dict(file_types=dict(Counter(PurePosixPath(p).suffix.lower() or "(none)" for p in self.files)),
                          max_depth=max((r["depth"] for r in self.files.values()), default=0),
                          archives=self.archives,
                          same_name_different_content=sorted(x["name"] for x in self.same_names())),
            input_paths_without_copy=loose[:200],
            not_opened=self.skipped[:200],
            read_errors=self.errors[:200],
            recoveries=[dict(sha256=r["sha256"], source=r["src"], target=r["dst"], status="restored")
                        for r in self.recovered] + self.unrecovered,
            case_digests_without_file=[dict(where=d["where"], sha256=d["sha256"]) for d in self.case_digests() if not d["matches"]],
            uncertainty=list(self.notes),
            evidence=["_vault/manifest.json", "_vault/manifest-sha256.txt", "_vault/HANDOFF.md"],
            rerun=(("复跑：产生本交付的脚本副本在 _vault/run.py（输入只读，重复执行结果一致）。"
                    if (self.out / "_vault/run.py").is_file() else "") +
                   f"复核：python3 {Path(__file__).name} verify <输出目录> --src <输入目录>，逐项重算 SHA-256；"
                   "或在输出目录里执行 sha256sum -c _vault/manifest-sha256.txt。"))

    def _trace(self):
        """(output rows, problems): every delivered file with the inputs that have the same SHA-256."""
        outputs, problems = self._outputs(), []
        made_dirs = {o["path"].split("/", 1)[0] for o in outputs if o["kind"] == "copy" and "/" in o["path"]}
        for o in outputs:
            if o["kind"] == "link":
                problems.append("link in output: " + o["path"])
            elif o["kind"] != "copy" and "/" in o["path"] and o["path"].split("/", 1)[0] in made_dirs \
                    and o["path"] not in self.artifacts:
                problems.append(f"{o['path']} sits among copied objects but is not byte-identical to any input "
                                "(transcoded, edited or foreign file?)")
        return outputs, problems

    def _save_result(self,result):
        save(self.out / "result.json",result)

    def _stamp(self, result, problems, outputs, closed_by="finish"):
        manifest = dict(tool=f"archive-vault {VERSION}", case_id=self.case.get("case_id"), closed_by=closed_by,
                        scope=dict(skip=self.skip, only=self.only, controls=sorted(self.controls)),
                        inputs=[dict(path=p, sha256=r["sha256"], bytes=r["bytes"], archive=r["zip"],
                                     stored_as=[o["path"] for o in outputs if o["kind"] == "copy" and o["sha256"] == r["sha256"]])
                                for p, r in self.files.items()],
                        controls=[dict(path=p, sha256=r["sha256"], bytes=r["bytes"]) for p, r in self.controls.items()],
                        outputs=outputs, operations=self.ops,
                        not_opened=self.skipped, read_errors=self.errors, not_recovered=self.unrecovered,
                        notes=list(self.notes))
        save(self.out / "_vault/manifest.json", manifest)
        stale = self.out / "_vault/operations.jsonl"          # written by 9.0; the same rows are manifest["operations"]
        if stale.is_file():
            stale.unlink()
        _atomic(self.out / "_vault/HANDOFF.md", self._handoff(result, problems, outputs).encode())
        audit = self._audit(problems, outputs)
        audit.update(warnings=list(getattr(self, "_warnings", [])), stale_outputs_removed=list(getattr(self, "_removed", [])))
        save(self.out / "_vault/audit.json", audit)
        if isinstance(result, dict) and closed_by == "finish":
            self._save_result(result)          # exactly the fields the script filled, nothing added
        # Checksums in the format of sha256sum / BagIt manifests: `cd <output> && sha256sum -c _vault/manifest-sha256.txt`
        rows = []
        for f in sorted(self.out.rglob("*")):
            rel = f.relative_to(self.out).as_posix()
            if f.is_file() and not f.is_symlink() and not rel.startswith("_vault/") and "\n" not in rel and "\\" not in rel:
                rows.append(f"{sha(f)}  {rel}\n")
        _atomic(self.out / "_vault/manifest-sha256.txt", "".join(rows).encode())

    def _handoff(self, result, problems, outputs):
        """Hand-over sheet for the next person: what was delivered and from where, what was found in the input
        (copies, same names, look-alike versions with their differences), what was left out and why, how to re-check."""
        cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
        status = result.get("status") if isinstance(result, dict) else None
        types = Counter(PurePosixPath(p.split(SEP)[-1]).suffix.lower() or "(无扩展名)" for p in self.files)
        L = [f"# 交接说明（archive-vault {VERSION} 自动生成）", "",
             f"- 案例：{self.case.get('case_id')}；result.json 自报状态：{status}；工具核对发现的问题：{len(problems)} 个",
             f"- 输入：{len(self.files)} 个资料路径（其中压缩包成员 {len(self._members)} 个、隐藏路径下 "
             f"{sum(r['hidden'] for r in self.files.values())} 个），{len(self.groups)} 种不同内容，最深 "
             f"{max((r['depth'] for r in self.files.values()), default=0)} 层；依据文件 {len(self.controls)} 个",
             "- 文件类型：" + "，".join(f"{k} {n} 个" for k, n in sorted(types.items())),
             f"- 交付：{sum(o['kind'] == 'copy' for o in outputs)} 个复制件，{sum(o['kind'] == 'deliverable' for o in outputs)} 个清单类文件",
             "", "## 怎么复核", "",
             "```", f"python3 {Path(__file__).name} verify <本交付目录> --src <输入目录>", "```", "",
             "按 `_vault/manifest.json` 重算每个交付文件和每个来源（含压缩包成员）的 SHA-256，并指出清单之外多出来的文件。"
             "退出码 0 表示全部一致。" + ("复跑：`_vault/run.py` 是产生本交付的脚本，输入只读，重复执行结果相同。"
                                  if (self.out / "_vault/run.py").is_file() else ""),
             "", "## 交付文件与来源", "", "| 交付路径 | SHA-256 前 12 位 | 字节 | 类别 | 摘要相同的输入路径 |", "|---|---|---|---|---|"]
        for o in outputs[:300]:
            kind = {"copy": "复制件", "deliverable": "清单", "link": "链接（异常）"}[o["kind"]]
            L.append(f"| {cell(o['path'])} | {(o['sha256'] or '-')[:12]} | {o['bytes']} | {kind} | "
                     f"{cell('；'.join(o['origin'][:6]) + (' 等' if len(o['origin']) > 6 else '')) if o['kind'] == 'copy' else '（工具或脚本生成）'} |")
        if problems:
            L += ["", "## 核对发现的问题", ""] + [f"- {x}" for x in problems]
        dups = self.duplicates()
        if dups:
            L += ["", "## 字节相同的副本组（按内容判断，不看文件名）", ""]
            L += [f"- {d['sha256'][:12]}：" + "；".join(d["paths"]) for d in dups[:100]]
        same = self.same_names()
        if same:
            L += ["", "## 同名但内容不同（是不同的实物）", ""]
            L += [f"- {x['name']}：" + "；".join(f"{q}（{self.files[q]['sha256'][:12]}）" for q in x["paths"]) for x in same[:100]]
        vers = self.versions(limit=8)
        if vers:
            L += ["", "## 内容相近的文本及差异", "",
                  "按正文相似度找出的版本线索。谁替代谁以管理依据为准，这里只列差异。"]
            for x in vers:
                L += ["", f"A = {x['a']}", f"B = {x['b']}（相似度 {x['similarity']}）", ""]
                if x["cut"]:
                    L.append(f"- {x['cut'].upper()} 只是另一份开头的一段（疑似复制或上传中断），不是另一个版本")
                shown = [c for c in x["changes"] if (c["before"] or "").strip() or (c["after"] or "").strip()]
                for c in shown[:12]:
                    L.append(f"- A 第 {c['a_line'] or '-'} 行 `{cell((c['before'] or '')[:100])}` → B 第 {c['b_line'] or '-'} 行 `{cell((c['after'] or '')[:100])}`")
                if len(shown) > 12:
                    L.append(f"- …… 另有 {len(shown) - 12} 处")
        if self.skipped:
            L += ["", "## 没有打开的路径（无权限或声明禁读）", ""] + [f"- {x['path']}：{x['reason']}" for x in self.skipped[:100]]
        if self.errors:
            L += ["", "## 读取失败", ""] + [f"- {x['path']}：{x['reason']}" for x in self.errors[:100]]
        if self.recovered or self.unrecovered:
            L += ["", "## 按摘要恢复", ""]
            L += [f"- 已恢复 {r['dst']}（{r['sha256'][:12]}）来自 {r['src']}" for r in self.recovered]
            L += [f"- 未恢复 {r['target']}（{r['sha256'][:12]}）：授权范围内没有这个摘要的实物，没有用其他文件顶替" for r in self.unrecovered]
        stored = {o["sha256"] for o in outputs if o["kind"] == "copy"}
        loose = [p for p, r in self.files.items() if r["sha256"] not in stored]
        if loose:
            L += ["", "## 内容没有出现在交付里的输入路径", "",
                  "可能是被替代的旧版、与登记摘要不符的文件，或工单没有要求落库的资料；原因见 result.json。", ""]
            L += [f"- {q}（{self.files[q]['sha256'][:12]}）" for q in loose[:200]]
        if self.notes:
            L += ["", "## 不确定事项", ""] + [f"- {n}" for n in self.notes]
        return "\n".join(L) + "\n"

    def _contract_problems(self, result, optional=()):
        bad = []
        if "case_id" in self.case and not (type(result.get("case_id")) is type(self.case["case_id"])
                                           and result.get("case_id") == self.case["case_id"]):
            bad.append("case_id 与 case.json 里的不一样（应原样照抄）")
        names, extra = self.contract()
        for k in names:
            if k not in optional and k not in result:
                bad.append(f"契约字段不在 result.json 里：{k}")
            elif k not in optional and result[k] is None and k != "case_id":
                bad.append(f"契约字段的值是 None：{k}（确实没有答案就保持 None，并在结果里说明原因）")
        extra_keys = [k for k in result if names and k not in names and k != "case_id"]
        if extra_keys:
            bad.append(f"result.json 里有契约没有声明的键：{extra_keys}（工单没要求就删掉，内容放进契约字段或另存文件）")
        for k in extra:
            if k in optional:
                continue
            f = self.out / k.rstrip("/")
            if not (f.is_dir() if k.endswith("/") else f.exists()):
                bad.append(f"契约点名的交付物还不存在：{k}")
        return bad

    def finish(self, result, *, optional=()):
        """Check the run, write result.json (exactly the given fields) and the _vault/ evidence, print a report.
        A broken delivery (input or case.json changed, a delivered file missing or altered, a link in the output)
        is saved as partial and raised as ValueError with every problem listed. Doubts about contract fields or
        the status word are printed as reminders and recorded in _vault/audit.json; they change nothing."""
        bad = []
        for p, r in {**self.files, **self.controls}.items():
            if p not in self._members and sha(_path(self.src, p)) != r["sha256"]:
                bad.append("input changed during the run: " + p)
        for name, h in {**self._made, **self.artifacts}.items():
            f = _path(self.out, name)
            if not (f.is_file() and f.stat().st_nlink == 1 and sha(f) == h):
                bad.append("output missing or altered: " + name)
        mine = {*self._made, *self.artifacts}
        removed = []
        tops = {d.split("/", 1)[0] for d in self._made if "/" in d}
        for name, h in self._owned.items():
            f = self.out / name
            if name not in mine and name.split("/", 1)[0] in tops and f.is_file() and not f.is_symlink() and sha(f) == h:
                f.unlink()
                removed.append(name)
                for d in f.parents:
                    if d == self.out or any(d.iterdir()):
                        break
                    d.rmdir()
        for folder in sorted(tops):
            root = _path(self.out, folder)
            for p in root.rglob("*") if root.is_dir() else ():
                rel = p.relative_to(self.out).as_posix()
                if p.is_file() and not p.is_symlink() and rel not in mine:
                    bad.append(f"unexpected file in {folder}/ that this run did not put there: {rel}")
        if self._casehash and sha(self.casefile) != self._casehash:
            bad.append("case.json changed during the run")
        warn = [x for x in bad if x.startswith("unexpected file")]
        bad = [x for x in bad if not x.startswith("unexpected file")]
        warn += self._contract_problems(result, optional)
        names = self.contract()[0]
        result = json.loads(_json(result))
        if isinstance(result.get("status"), str) and DONE_WORD.match(result["status"].strip()) and \
                (self.unrecovered or self.errors):
            warn.append(f"status 写的是 {result['status']!r}，但有 {len(self.unrecovered)} 个恢复目标没有找到实物、"
                        f"{len(self.errors)} 个输入读取失败。工单若规定这种情况不算完成，请改 status 并说明")
        hollow = []

        def look(obj, where):
            if isinstance(obj, dict):
                for k, x in obj.items():
                    look(x, f"{where}.{k}" if where else str(k))
            elif isinstance(obj, list):
                for n, x in enumerate(obj):
                    look(x, f"{where}[{n}]")
            elif isinstance(obj, str) and obj.strip().strip("。.（）()").lower() in PLACEHOLDERS:
                hollow.append(f"{where}={obj!r}")
        look(result, "")
        if hollow:
            warn.append("这些值是占位词而不是事实：" + "，".join(hollow[:8]) + ("……" if len(hollow) > 8 else "") +
                        "。材料里只写了「待定」「待补」之类时，按「材料里没有的事实填 None 并说明」处理")
        asked = {r["sha256"] for r in self.recovered} | {r["sha256"] for r in self.unrecovered}
        orphan = [d for d in self.case_digests() if not d["matches"] and d["sha256"] not in asked]
        if orphan:
            warn.append("case.json 里这些摘要没有任何实物吻合，脚本也没有对它们调用 v.recover：" +
                        "，".join(f"{d['where']}（{d['sha256'][:12]}）" for d in orphan[:6]) + "。确认结果里已如实登记")
        outputs, extra = self._trace()
        bad += [x for x in extra if x.startswith("link")]
        self._warnings, self._removed = warn, removed
        if bad and ("status" in result or "status" in names):
            result["status"] = self._partial_word()
        script = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
        kept = self.out / "_vault/run.py"
        if script and script.is_file() and script.suffix == ".py" and script.stat().st_size < 200000 \
                and script.resolve() != Path(__file__).resolve():
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(script, kept)
        elif kept.is_file():
            kept.unlink()                 # a script copy left by an earlier run would not describe this one
        self._stamp(result, bad, outputs)
        save(self.work / "vault_state.json", dict(owned=dict(self._made)))
        self._done = True
        need(not bad, "result.json saved as PARTIAL. Fix and rerun:\n- " + "\n- ".join(bad))
        print(self._report(result, outputs))
        return dict(inputs=len(self.files), copied=len(self._made), recover_found=len(self.recovered),
                    recover_not_found=len(self.unrecovered), deliverables=len(self.artifacts),
                    outputs=len(outputs), problems=0)

    def _report(self, result, outputs):
        """Closing report printed by finish(): what was checked, the delivered tree with sources, every result field."""
        def brief(x):
            if isinstance(x, str):
                return json.dumps(x if len(x) <= 60 else x[:57] + "…", ensure_ascii=False)
            if isinstance(x, list):
                return f"[{len(x)} 项]"
            if isinstance(x, dict):
                return "{" + f"{len(x)} 键" + "}"
            return json.dumps(x)
        names = self.contract()[0]
        warn = list(getattr(self, "_warnings", []))
        lines = [f"===== 已收尾，核对通过：{self.shown['out']} =====",
                 f"输入 {len(self.files) + len(self.controls)} 个文件（含依据）运行前后摘要一致；"
                 f"复制件 {sum(o['kind'] == 'copy' for o in outputs)} 个已逐个回读，SHA-256 与来源相同；"
                 f"result.json 只含你填的 {len(result)} 个键" + (f"（契约声明 {len(names)} 个字段）" if names else "") + "。"]
        if warn:
            lines.append(f"!! 有 {len(warn)} 条提醒（不影响已保存的结果；属实就改 run.py 重跑，不属实就忽略）：")
            lines += [f"   - {w}" for w in warn]
        if self.unrecovered:
            lines.append(f"按摘要没有找到实物的恢复目标 {len(self.unrecovered)} 个，已记入 _vault/audit.json，没有用别的文件顶替。")
        lines.append("交付目录（复制件标出来源；多个来源只列第一个）：")
        for o in outputs[:80]:
            src = f"  <= {o['origin'][0]}" + (f" 等 {len(o['origin'])} 处" if len(o["origin"]) > 1 else "") if o["kind"] == "copy" and o["origin"] else ""
            lines.append(f"  {o['path']}  {o['sha256'][:12] if o['sha256'] else '-'}  {o['bytes']}B{src}")
        if len(outputs) > 80:
            lines.append(f"  …… 另有 {len(outputs) - 80} 个，全部在 _vault/manifest.json")
        lines.append("result.json 各字段：" + "；".join(f"{k}={brief(v)}" for k, v in result.items()))
        body = json.dumps(result, ensure_ascii=False, indent=1)
        room = 9000
        if len(body) <= room:
            lines.append(f"----- result.json 全文 -----\n{body}")
            room -= len(body)
            for name in sorted(self.artifacts):
                try:
                    text_ = (self.out / name).read_text(encoding="utf8")
                except (OSError, ValueError):
                    continue
                if len(text_) <= min(room, 3000):
                    lines.append(f"----- {name} 全文 -----\n{text_.rstrip()}")
                    room -= len(text_)
            lines.append("----- 以上就是交付内容，直接在这里复核；不必再打开这些文件 -----")
        lines.append("复核材料在 _vault/ 下：manifest.json（每个交付文件的摘要和来源）、manifest-sha256.txt（sha256sum -c 可直接核对）、"
                     "audit.json（范围、计数、未打开和未恢复的项）、HANDOFF.md（给接手人的交接说明）、run.py（本次脚本）。"
                     "它们不属于工单契约，result.json 里没有加任何东西，保留即可。")
        lines.append("到此完成：不需要再运行 seal 或 verify，也不需要再写校验脚本。要改结果就改 run.py 整份重跑。")
        return "\n".join(lines)


# ---------- command line ----------

def seal(src="/input", out="/app/output", work="/app/work", skip=None):
    """For a delivery made without finish(): inventory the input again, trace every output file to the
    inputs with the same SHA-256 and write the _vault/ evidence (manifest, checksums, audit, hand-over sheet).
    result.json is read, never written."""
    v = Vault(src, out, work, skip=skip)
    target = Path(out) / "result.json"
    try:
        result = read(target)
    except (ValueError, OSError):
        result = None
    try:
        prior = read(Path(out) / "_vault/manifest.json")
    except (ValueError, OSError):
        prior = None
    prior = prior if isinstance(prior, dict) and isinstance(prior.get("outputs"), list) else None
    outputs, extra = v._trace()
    now = {o["path"]: o["sha256"] for o in outputs}
    if prior:
        # A delivery closed by finish(): keep what only that run knew (copy log, recoveries that found nothing, notes).
        v.ops = [r for r in prior.get("operations", []) if isinstance(r, dict) and now.get(r.get("dst")) == r.get("sha256")]
        v.recovered = [r for r in v.ops if r.get("op") == "restore"]
        v.unrecovered = [r for r in prior.get("not_recovered", []) if isinstance(r, dict)]
        v.notes = [str(n) for n in prior.get("notes", [])]
        v.artifacts = {o["path"]: o["sha256"] for o in prior["outputs"]
                       if o.get("kind") == "deliverable" and now.get(o.get("path")) == o.get("sha256")}
        same_in = {r.get("path"): r.get("sha256") for r in prior.get("inputs", [])} == {q: r["sha256"] for q, r in v.files.items()}
        if prior.get("closed_by") == "finish" and same_in and now == {o.get("path"): o.get("sha256") for o in prior["outputs"]} \
                and (Path(out) / "_vault/audit.json").is_file():
            return dict(sealed=True, unchanged=True, outputs=len(outputs), copies=sum(o["kind"] == "copy" for o in outputs),
                        inputs=len(v.files), problems=[],
                        note="finish() 已经封存过这份交付，之后没有任何文件变化；seal 没有改动任何东西。")
        outputs = v._outputs()
    problems = v._contract_problems(result) if isinstance(result, dict) else ["result.json is missing or not a JSON object"]
    problems += extra
    v._stamp(result if isinstance(result, dict) else None, problems, outputs, closed_by="seal")
    return dict(sealed=True, outputs=len(outputs), copies=sum(o["kind"] == "copy" for o in outputs),
                inputs=len(v.files), problems=problems)


def verify(out="/app/output", src=None):
    """Independent re-check of a delivered library: every output digest, files that appeared since, and (with
    src) every input digest, archive members included."""
    out = Path(out)
    manifest = read(out / "_vault/manifest.json")
    bad = []
    listed = set()
    for row in manifest["outputs"]:
        listed.add(row["path"])
        f = out / row["path"]
        if not f.is_file() or f.is_symlink():
            bad.append(dict(path=row["path"], problem="missing or not a regular file"))
        elif sha(f) != row["sha256"]:
            bad.append(dict(path=row["path"], problem="digest differs from manifest"))
    for p in sorted(out.rglob("*")):
        rel = p.relative_to(out).as_posix()
        if p.is_file() and rel != "result.json" and not rel.startswith("_vault/") and rel not in listed:
            bad.append(dict(path=rel, problem="not in manifest (added after the run)"))
    stored = {r["path"]: r["sha256"] for r in manifest["outputs"]}
    for row in manifest["inputs"]:
        for t in row.get("stored_as", []):
            if stored.get(t) != row["sha256"]:
                bad.append(dict(path=row["path"], problem=f"stored object {t} differs from source digest"))
    if src:
        with tempfile.TemporaryDirectory() as tmp:
            now = Vault(src, Path(tmp) / "o", Path(tmp) / "w", skip=manifest["scope"]["skip"],
                        only=manifest["scope"]["only"] or None, control=manifest["scope"]["controls"])
        for row in manifest["inputs"]:
            if (now.files.get(row["path"]) or {}).get("sha256") != row["sha256"]:
                bad.append(dict(path=row["path"], problem="source missing or changed since the run"))
    return dict(ok=not bad, outputs=len(manifest["outputs"]), inputs=len(manifest["inputs"]), problems=bad)


def _listing(src, skip=()):
    rows = []
    for base, dirs, files in os.walk(src, onerror=lambda e: rows.append(f"  !! 无法列出 {e.filename}: {e.strerror}")):
        rel = Path(base).relative_to(src).as_posix()
        for d in sorted(dirs):
            sub = d if rel == "." else f"{rel}/{d}"
            if _under(sub, skip):
                rows.append(f"  -- 未打开 {sub}/")
                dirs.remove(d)
        dirs.sort()
        for name in sorted(files):
            p = Path(base) / name
            r = p.relative_to(src).as_posix()
            if _under(r, skip):
                rows.append(f"  -- 未打开 {r}")
                continue
            try:
                st = p.lstat()
                rows.append(f"  {st.st_size:>9}  {r}" + (" -> 符号链接" if p.is_symlink() else ""))
            except OSError as e:
                rows.append(f"  !! {r}: {e.strerror}")
    return rows


def _short(text_, limit):
    return text_ if len(text_) <= limit else text_[:limit - 1] + "…"


def _numbered(body, limit):
    lines = body.splitlines()
    shown = lines[:limit]
    tail = [f"      …… 共 {len(lines)} 行，其余用 v.text(路径) 读取"] if len(lines) > limit else []
    return "\n".join([f"  {n:>3}| {s}" for n, s in enumerate(shown, 1)] + tail)


def _case_digests(obj, where=""):
    if isinstance(obj, dict):
        tag = next((str(obj[k]) for k in ("link_id", "id", "doc_id", "name", "old_path", "previous_path") if k in obj), "")
        for k, v in obj.items():
            if isinstance(v, str) and HEX64.fullmatch(v.strip()):
                yield f"{where}.{k}" if where else str(k), tag, v
            else:
                yield from _case_digests(v, f"{where}.{k}" if where else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _case_digests(v, f"{where}[{i}]")


PAGE = 28000                     # bytes per screen of `facts`
BANNER = ("【archive-vault facts】下面是这张工单的全部事实：case.json 全文、目录盘点（含压缩包成员和隐藏路径）、"
          "副本与版本线索、摘要核对、每个文本文件按原编码解码后的正文。\n"
          "禁读路径没有打开。看完即可写 /app/work/run.py；不必再列目录、算哈希或逐个打开输入文件。\n"
          "输出目录里已先存了一份占位的 result.json（各字段为空，状态为未完成），finish 会覆盖它，不用看。")


def facts(src="/input", out="/app/output", work="/app/work", *, only=None, skip=None, control=None, budget=26000, page=1):
    """Everything a careful archivist checks before touching a file, in one text. The full text is also saved
    as work/vault_facts.md, so a truncated screen can be read again without recomputing."""
    src = Path(src)
    parts, raw_text = [BANNER], ""
    for name in ("task.md", "case.json"):
        f = src / name
        if f.is_file():
            body = decode(f.read_bytes())[0] or ""
            raw_text += body
            if name == "case.json":
                parts.append(f"===== {name} ({len(body.encode())} bytes) =====\n" +
                             (body if len(body) <= 20000 else body[:20000] + f"\n…… 已截断，其余请直接读 {f}"))
            else:
                parts.append(f"（{name} 共 {len(body.encode())} 字节，此处不重复；还没读过就先读 {f}）")
    try:
        case = read(src / "case.json")
    except (ValueError, OSError):
        case = {}
    auto = scope(src, case if isinstance(case, dict) else {})
    if skip is None and not auto["skip"] and RESTRICT_WORD.search(raw_text):
        parts.append("===== 输入清单（仅 stat，尚未打开任何资料） =====\n" + "\n".join(_listing(src)))
        parts.append("!! 工单提到了禁读或无权限的路径，但 case.json 里没有能自动识别的字段。为避免误读，尚未打开任何资料。\n"
                     f"请重跑并写明路径：python3 {Path(__file__)} facts --skip <禁读路径…>\n"
                     "（确认没有禁读路径时写 --skip 不带参数）")
        return "\n\n".join(parts)
    v = Vault(src, out, work, only=only, skip=skip, control=control)
    target = Path(out) / "result.json"
    if v.case and not target.exists():
        save(target, {"case_id": v.case.get("case_id"), **{k: None for k in v.contract()[0] if k != "case_id"},
                      **({"status": v._partial_word()} if "status" in v.contract()[0] or not v.contract()[0] else {})})
        save(Path(out) / "_vault/audit.json", dict(tool=f"archive-vault {VERSION}", complete=False,
                                                   problems=["only the facts step has run; nothing stored yet"]))

    # --- decode each distinct content once
    info, blobs = {}, {}
    for p, r in {**v.files, **v.controls}.items():
        h = r["sha256"]
        if h in info:
            continue
        if r["bytes"] > 2 << 20:
            info[h] = dict(enc="large", text=None, newline=None)
            continue
        raw = v.blob(p)
        blobs[h] = raw
        s, enc = decode(raw) if raw else ("", "empty")
        nl = None
        if s:
            crlf, lf = s.count("\r\n"), s.count("\n")
            nl = "CRLF" if crlf and crlf == lf else "LF" if not crlf else "mixed"
        info[h] = dict(enc=enc, text=s, newline=nl)

    def flags(p, r):
        i = info[r["sha256"]]
        f = []
        if r["hidden"]:
            f.append("隐藏")
        if i["enc"] == "empty":
            f.append("空文件")
        elif i["enc"] == "binary":
            f.append("二进制")
        elif i["enc"] == "large":
            f.append("大文件")
        elif i["enc"] not in ("utf-8", "ascii"):
            f.append(i["enc"])
        if i["newline"] in ("CRLF", "mixed"):
            f.append(i["newline"])
        return f

    out_lines = [f"===== 盘点：{len(v.files)} 个资料路径（其中压缩包成员 {len(v._members)} 个、隐藏路径下 "
                 f"{sum(r['hidden'] for r in v.files.values())} 个），{len(v.groups)} 种不同内容，{len(v.controls)} 个依据文件，"
                 f"{len(v.skipped)} 个未打开，{len(v.errors)} 个读取失败 ====="]
    if v.only:
        out_lines.append(f"  资料根（来自 case.json）：{v.only}")
    for s in v.skipped:
        out_lines.append(f"  -- 未打开 {s['path']}（{s['reason']}）")
    for e in v.errors:
        out_lines.append(f"  !! 读取失败 {e['path']}: {e['reason']}（如实登记，不得静默跳过）")
    for o in v.outside:
        out_lines.append(f"  .. 资料根之外，仅列名 {o['path']}（{o['bytes']} 字节）")
    for z, a in v.archives.items():
        out_lines.append(f"  压缩包 {z}: {a['members']} 个成员文件，成员名编码 {a['name_encoding']}（已还原为可读名称）；"
                         f"成员路径写作 <压缩包路径>{SEP}<成员路径>")
    group = {h: i for i, h in enumerate((h for h, p in v.groups.items() if len(p) > 1), 1)}
    out_lines.append("  sha256前12位    字节  路径  [标记]  =组N 表示第 N 组字节相同的副本")
    for p, r in v.files.items():
        mark = f"  =组{group[r['sha256']]}" if r["sha256"] in group else ""
        fl = flags(p, r)
        out_lines.append(f"  {r['sha256'][:12]} {r['bytes']:>7}  {p}" + (f"  [{'，'.join(fl)}]" if fl else "") + mark)
    for p, r in v.controls.items():
        fl = flags(p, r)
        out_lines.append(f"  {r['sha256'][:12]} {r['bytes']:>7}  {p}  [依据" + ("，" + "，".join(fl) if fl else "") + "]")

    dups, same = v.duplicates(), v.same_names()
    if dups:
        out_lines.append(f"===== 字节相同的副本组 {len(dups)} 组（去重只看 SHA-256） =====")
        out_lines += [f"  组{group[d['sha256']]} {d['sha256'][:12]}: {d['paths']}" for d in dups]
    if same:
        out_lines.append("===== 同名但内容不同（是不同实物，不得互相覆盖） =====")
        out_lines += [f"  {x['name']}: {x['paths']}" for x in same]

    first = {h: ps[0] for h, ps in v.groups.items()}
    norm = defaultdict(list)
    for h, p in first.items():
        s = info[h]["text"]
        if s:
            norm[hashlib.sha256(s.replace("\r\n", "\n").lstrip("﻿").encode()).hexdigest()].append(h)
    same_text = [hs for hs in norm.values() if len(hs) > 1]
    if same_text:
        out_lines.append("===== 文字相同但字节不同（转码或换行符被改过；按字节算不是同一份实物，摘要不同） =====")
        for hs in same_text:
            out_lines.append("  " + "  ≠  ".join(f"{first[h]}（{h[:12]}，{info[h]['enc']}，{info[h]['newline']}）" for h in hs))
    cuts = []
    sized = sorted((len(b), h) for h, b in blobs.items() if h in first and len(b) >= 16)[:400]
    for i, (na, a) in enumerate(sized):
        for nb, b in sized[i + 1:]:
            if nb > na and blobs[b].startswith(blobs[a]):
                cuts.append((a, b, na, nb))
    if cuts:
        out_lines.append("===== 残缺件：前者是后者开头的一段（疑似复制或上传中断） =====")
        out_lines += [f"  {first[a]}（{na} 字节，{a[:12]}）是 {first[b]}（{nb} 字节，{b[:12]}）的前 {na} 字节" for a, b, na, nb in cuts[:12]]
    done = {frozenset(hs) for hs in same_text} | {frozenset((a, b)) for a, b, _, _ in cuts}
    parts_only = {a for a, _, _, _ in cuts}
    mats = [h for h in first if info[h]["text"] and len(info[h]["text"]) <= 20000 and h not in parts_only][:60]
    pairs = []
    for i, a in enumerate(mats):
        for b in mats[i + 1:]:
            if any({a, b} <= s for s in done):
                continue
            ta, tb = info[a]["text"], info[b]["text"]
            ratio = difflib.SequenceMatcher(None, ta.splitlines(), tb.splitlines(), autojunk=False).ratio()
            if ratio >= 0.5:
                pairs.append((ratio, a, b))
    if pairs:
        out_lines.append("===== 内容相近的文件对（可能是版本关系；谁替代谁以管理依据为准，不看文件名和时间） =====")
        for ratio, a, b in sorted(pairs, reverse=True)[:3]:
            out_lines.append(f"  A={first[a]}\n  B={first[b]}  相似度 {ratio:.2f}")
            x, y = info[a]["text"].splitlines(), info[b]["text"].splitlines()
            shown = 0
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
                if op != "equal" and shown < 4:
                    shown += 1
                    out_lines.append(f"    A第{i1 + 1}行: {' / '.join(x[i1:i2])[:120]!r}\n    B第{j1 + 1}行: {' / '.join(y[j1:j2])[:120]!r}")

    # --- digests written in the evidence vs. real files
    refs, declared = [], []
    for where, tag, val in _case_digests(v.case):
        declared.append(("case.json " + where, tag, val, "", False))
    shorts = []
    for p, r in v.controls.items():
        s = info[r["sha256"]]["text"]
        if p in ("case.json", "task.md") or not s:
            continue
        for n, line in enumerate(s.splitlines(), 1):
            lead = [c.strip() for c in re.split(r"[,\t|]", line.strip())[:2]]
            tag = "/".join(c for c in lead if 0 < len(c) <= 16 and not HEX64.search(c))
            for m in HEX64.finditer(line):
                padded = "," in line and (line[m.end():m.end() + 1] in (" ", "\u3000") or
                                          line[max(0, m.start() - 1):m.start()] in (" ", "\u3000"))
                declared.append((f"{p} 第{n}行", tag, m.group(0), line, padded))
            for m in HEXP.finditer(line):
                tok = m.group(0)
                if not (re.search(r"\d", tok) and re.search(r"[a-fA-F]", tok)):
                    continue
                found = v.find(tok)
                if found or re.search(r"SHA|摘要|哈希|校验|digest|checksum", line, re.I):
                    shorts.append(f"  {p} 第{n}行 前缀 {tok}: " + (f"吻合 {found[:4]}" if found else "没有吻合的实物"))
    known = {digest(w) for _, _, w, _, _ in declared}
    seen_ref = set()
    for where, tag, written, line, padded in declared:
        h = digest(written)
        found = v.find(h)
        note = ("（原文为大写）" if written != written.lower() else "") + ("（原文带空白）" if padded else "")
        if not found:
            state = "没有任何获准读取的实物是这个摘要"
        elif h in group:
            state = f"吻合 组{group[h]}（{len(found)} 个路径）"
        else:
            state = f"吻合 {found[0]}"
        clash = []
        for name, ps in v.names.items():
            if len(name) >= 4 and name in line:
                for q in ps:
                    hq = v.files[q]["sha256"]
                    if hq != h:
                        clash.append(f"{q}（{hq[:12]}，" + ("它与依据里另一处摘要吻合" if hq in known else "依据里没有它的摘要") + "）")
        if clash:
            state += f"；这一行里的文件名还对应摘要不同的实物：{'；'.join(clash[:3])}"
        if (where, h) not in seen_ref:
            seen_ref.add((where, h))
            refs.append(dict(where=where, label=tag, sha256=h, matches=found, text=f"  {where} [{tag}] {h[:12]}…{note}: {state}"))
    if refs:
        out_lines.append("===== 依据里写明的 SHA-256 与实物核对（大小写、空白已归一；找不到就如实记录，不得顶替） =====")
        out_lines += [r["text"] for r in refs[:60]]
    if shorts:
        out_lines.append("===== 依据里的摘要前缀 =====")
        out_lines += list(dict.fromkeys(shorts))[:30]

    # --- two-column mapping tables: follow the chains
    tables, cells = {}, defaultdict(set)
    for p in v.controls:
        if p.lower().endswith((".csv", ".tsv")):
            try:
                tables[p] = v.table(p, strict=False)
            except (ValueError, OSError):
                continue
            for row in tables[p]:
                for x in row.values():
                    cells[p].add(x)
    chains = []
    for p, rows in tables.items():
        if rows and len(rows[0]) == 2 and len(rows) >= 2:
            a, b = list(rows[0])
            step = {r[a]: r[b] for r in rows}
            if not any(x in step for x in step.values()):
                continue
            owner = {}
            for q, qrows in tables.items():
                if q != p:
                    for r in qrows:
                        for x in r.values():
                            owner.setdefault(x, f"{q} 的 {next(iter(r.values()))} 行")
            ends = {x for x in step.values() if x not in step}
            good, bad = resolve(step, ends)
            lines = []
            for name in step:
                if name in bad:
                    lines.append(f"  {name} ⇒ 循环引用，解析不到终点")
                else:
                    end = good[name]
                    lines.append(f"  {name} ⇒ {end}" + (f"  （{owner[end]}）" if end in owner else "  （终点不在其他依据表的任何单元格里：悬空）"))
            chains.append(dict(table=p, lines=lines))
    if chains:
        out_lines.append("===== 两列映射表逐跳解析（别名、旧路径之类） =====")
        for c in chains:
            out_lines.append(f"  [{c['table']}]")
            out_lines += ["  " + s for s in c["lines"]]

    head = "\n".join(out_lines)
    shown = [(p, r) for p, r in v.controls.items() if p not in ("case.json", "task.md")] + \
            [(first[h], v.files[first[h]]) for h in first]
    texts = [(p, r) for p, r in shown if info[r["sha256"]]["text"]]
    per = max(8, min(60, max(4000, budget - len(head)) // max(1, len(texts)) // 45))
    views = ["===== 内容预览（已按各自编码解码；行号供引用；副本只显示一次） ====="]
    for p, r in shown:
        i = info[r["sha256"]]
        twins = [q for q in v.groups.get(r["sha256"], []) if q != p]
        tail = f"  （同字节副本 {len(twins)} 个）" if twins else ""
        if i["text"]:
            views.append(f"--- {p}  [{i['enc']}]{tail}")
            views.append(_numbered(i["text"], 200 if p in v.controls else per))
            low = p.lower()
            try:
                if low.endswith((".csv", ".tsv")):
                    rows = v.table(p, strict=False)
                    views.append(f"      v.table(路径) -> {len(rows)} 行，列 {json.dumps(list(rows[0]) if rows else [], ensure_ascii=False)}")
                elif low.endswith(".bib"):
                    views.append("      v.bib(路径) -> " + _short(json.dumps(v.bib(p), ensure_ascii=False), 400))
                elif not low.endswith((".json", ".jsonl", ".yaml", ".yml")):
                    got = _fields(i["text"])
                    if got:
                        views.append("      v.fields(路径) -> " + _short(json.dumps(got, ensure_ascii=False), 400))
                else:
                    got = _fields(i["text"]) if low.endswith((".yaml", ".yml")) else None
                    if got:
                        views.append("      v.fields(路径) -> " + _short(json.dumps(got, ensure_ascii=False), 400))
            except (ValueError, OSError, KeyError):
                pass
        elif i["enc"] != "empty":
            views.append(f"--- {p}: {i['enc']}，{r['bytes']} 字节，按字节管理{tail}")
    # --- pages: no screen is longer than PAGE bytes, whatever the harness does with long output
    blocks = ["\n\n".join(parts)]
    for line in out_lines:
        if line.startswith("=====") or not blocks:
            blocks.append(line)
        else:
            blocks[-1] += "\n" + line
    for line in views:
        if line.startswith(("---", "=====")):
            blocks.append(line)
        else:
            blocks[-1] += "\n" + line
    pages, cur = [], ""
    for blk in blocks:
        pieces = [blk]
        if len(blk.encode()) > PAGE - 400:
            pieces, part = [], ""
            for line in blk.split("\n"):
                if part and len((part + line).encode()) > PAGE - 400:
                    pieces.append(part.rstrip("\n"))
                    part = ""
                part += line + "\n"
            pieces.append(part.rstrip("\n"))
        for piece in pieces:
            if cur and len((cur + piece).encode()) > PAGE - 400:
                pages.append(cur.rstrip("\n"))
                cur = ""
            cur += piece + "\n"
    pages.append(cur.rstrip("\n"))
    here = Path(__file__)
    need(1 <= page <= len(pages), f"facts has {len(pages)} page(s)")
    foot = ("下一步：按 SKILL.md 的模板写 /app/work/run.py。脚本里用 v.files / v.find() 取完整摘要和路径；"
            f"本页全文另存在 {Path(str(work)) / 'vault_facts.md'}（内容与这里相同，不必再读）。")
    if len(pages) > 1:
        foot = (f"—— 第 {page}/{len(pages)} 页 ——  " +
                (f"下一页（内容预览等）：python3 {here} facts --page {page + 1}\n" if page < len(pages) else "已是最后一页。\n") + foot)
    full = pages[page - 1] + "\n\n" + foot
    (v.work / "vault_facts.md").write_text("\n\n".join(parts) + "\n\n" + head + "\n" + "\n".join(views) + "\n", encoding="utf8")
    return full


def demo(root=None):
    """Synthetic example (not a contest case): a renamed copy, one name with two contents, a GBK table inside
    a ZIP, a UTF-16 note, an off-limits folder, a file found by digest and a digest nobody has."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(root or tmp)
        src = base / "input"
        m1, m2 = "# 巡测方法\n编号：M1\n每点停留：30 秒\n", "# 巡测方法\n编号：M2\n每点停留：45 秒\n"
        docs = {"收件/一期/方法.md": m1.encode(), "收件/二期/方法.md": m2.encode(), "备份/方法 (副本) #1.md": m1.encode(),
                "收件/记事.txt": b"\xff\xfe" + "编号：N1\r\n记录人：示例\r\n".encode("utf-16-le"),
                "私人/勿动.txt": "不在授权范围".encode()}
        for name, body in docs.items():
            (src / name).parent.mkdir(parents=True, exist_ok=True)
            (src / name).write_bytes(body)
        table_bytes = "站位,读数\nH1,0.42\n".encode("gbk")
        with zipfile.ZipFile(src / "收件/回传.zip", "w") as z:
            z.writestr("回传/读数表.csv", table_bytes)
        lost = hashlib.sha256(table_bytes).hexdigest()
        save(src / "case.json", dict(case_id="demo-1", restricted_paths=[{"path": "私人/"}], output_contract={
            "result.json": dict(case_id="string", status="complete | partial", catalog=[], issues=[]),
            "index.json": {}, "library/": "objects"}))
        v = Vault(src, base / "output", base / "work")
        R = v.draft(issues=[])
        R["catalog"] = []
        for p in sorted(v.files):
            if p.endswith(".md") and not p.startswith("备份/"):
                i = v.fields(p)["编号"]
                row = v.copy(p, f"library/{i}.md")
                R["catalog"].append(dict(id=i, path=row["dst"], sha256=row["sha256"], sources=v.find(row["sha256"])))
        found = v.recover(lost.upper() + " ", "recovered/读数表.csv")
        missing = v.recover("0" * 64, "recovered/无此文件.md")
        R["issues"].append("摘要 000…0 没有吻合的实物，未恢复，未用其他版本顶替")
        v.write("index.json", reverse(R["catalog"], {"旧称/方法终稿.md": "M2"}))
        R["status"] = "partial"
        summary = v.finish(R)
        check = verify(base / "output", src)
        need(found and found["src"].endswith("回传.zip!/回传/读数表.csv") and missing is None and check["ok"]
             and summary["copied"] == 3 and v.fields("收件/记事.txt")["编号"] == "N1"
             and not any("勿动" in p for p in v.files), "demo self-check failed")
        return dict(summary, verify=check["ok"], member_found=found["src"], not_opened=[s["path"] for s in v.skipped])


def main(argv=None):
    import argparse
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", nargs="?", default="facts", choices=["facts", "brief", "scan", "seal", "verify", "demo"])
    a.add_argument("path", nargs="?")
    a.add_argument("--src", default="/input")
    a.add_argument("--out", default="/app/output")
    a.add_argument("--work", default="/app/work")
    a.add_argument("--only", nargs="*")
    a.add_argument("--skip", nargs="*")
    a.add_argument("--control", nargs="*")
    a.add_argument("--page", type=int, default=1)
    ns = a.parse_args(argv)
    if ns.command in ("facts", "brief", "scan"):
        print(facts(ns.src, ns.out, ns.work, only=ns.only or None, skip=ns.skip, control=ns.control, page=ns.page))
    elif ns.command == "seal":
        report = seal(ns.src, ns.path or ns.out, ns.work, ns.skip)
        print(_json(report))
    elif ns.command == "verify":
        report = verify(ns.path or ns.out, ns.src if Path(ns.src).is_dir() else None)
        print(_json(report))
        return 0 if report["ok"] else 1
    else:
        print("示例输出（合成材料，非正式案例）:", _json(demo(ns.path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
