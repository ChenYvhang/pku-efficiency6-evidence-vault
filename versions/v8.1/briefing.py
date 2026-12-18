"""Question-focused preview. All data and physical line numbers come from the scoped KB."""
import json
import re
import math
from vault import _case_digests
import shlex
from collections import Counter
from pathlib import Path

def tokens(s):
    s=s.casefold()
    out=set(re.findall(r"[a-z0-9][a-z0-9_.:/-]{1,}",s))
    for word in re.findall(r"[\u3400-\u9fff]+",s):
        out.update(word[i:i+2] for i in range(len(word)-1))
    return out

def queries(case):
    raw=next((case[k] for k in ("questions","queries","tasks") if case.get(k)),[])
    if isinstance(raw,dict):
        raw=list(raw.values())
    if not isinstance(raw,list):
        return []
    out=[]
    for q in raw:
        if isinstance(q,dict):
            q=next((q[k] for k in ("question","query","text","prompt","request") if q.get(k)),q)
        terms=tokens(str(q))
        # Standalone one-character categories in tables are often embedded in Chinese prose.
        terms.update("@"+c for c in re.findall(r"[\u3400-\u9fff]",str(q)))
        if terms:
            out.append(terms)
    return out

def select(lines, qs, budget=12):
    """Keep table headings. Round-robin gives a later question a chance even with repeated rows."""
    if len(lines)<=budget:
        return list(range(len(lines)))
    top=set(range(min(3,len(lines))))
    if budget<=len(top):return sorted(top)[:budget]
    first=next((i for i,s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")),None)
    if first is not None:
        top.add(first)
    vocab=set().union(*qs)
    def values(s):
        return tokens(s)|{"@"+x.strip() for x in re.split(r"[,\t|;]",s)
                          if re.fullmatch(r"[\u3400-\u9fff]",x.strip())}
    present=[values(line)&vocab for line in lines]
    freq=Counter(t for terms in present for t in terms)
    weight={k:1+math.log((len(lines)+1)/(1+v)) for k,v in freq.items()}
    # A query appearing identically on nearly every row should not crowd out identifiers.
    ranks=[]
    for q in qs:
        scores=[(sum(weight[t] for t in sorted(terms&q)),i) for i,terms in enumerate(present) if terms&q and i not in top]
        if scores:
            scores.sort(key=lambda x:(-x[0],x[1]))
            ranks.append([i for score,i in scores[:budget] if score>=0.42*scores[0][0]])
    for k in range(budget):
        for ids in ranks:
            if k<len(ids):
                top.add(ids[k])
                if len(top)>=budget:return sorted(top)
    if len(top)<budget:top.add(len(lines)-1)
    return sorted(top)

_HEX=re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")

def _references(v):
    """Prioritize exact byte matches, keeping conflicting ledger entries as separate leads."""
    by_hash={}
    if len(v.groups)<32:return {}
    for p,r in v.controls.items():
        if p in ("task.md","case.json") or r["bytes"]>2<<20:continue
        try:lines=v.lines(p)
        except ValueError:continue
        for i,line in enumerate(lines,1):
            first=re.split(r"[,\t|]",line,maxsplit=1)[0].strip()
            tag=first if re.fullmatch(r"[\w.\-]{1,22}",first) else f"{_filename(p)}@{i}"
            for h in _HEX.findall(line):
                by_hash.setdefault(h.lower(),[]).append(tag)
    return by_hash if len(set(v.groups)&set(by_hash))>=5 else {}

def _filename(p):
    return p.rsplit("/",1)[-1]

def _blocks(v,task,materials=False):
    yield "【evidence-vault init】n|为原位置。摘要仅显示前缀，按行号引用。"
    if not materials:
        if task.strip():
            yield "task.md\n"+task.strip()
        yield "case.json\n"+json.dumps(v.case,ensure_ascii=False,separators=(",",":"))
    yield f"{len(v.files)} 路径，{len(v.groups)} 种内容，{len(v.duplicates())} 副本组。"
    for x in v.skipped:yield "-- 未打开 "+x["path"]
    for x in v.errors:yield "!! 失败 "+x["path"]+" "+x["reason"]
    for x in v.outside:yield "-- 范围外 "+x["path"]
    qs=queries(v.case)
    pointers=_references(v)
    front=[p for p in v.controls if p not in ("case.json","task.md")]
    heads={h:ps[0] for h,ps in v.groups.items() if ps}
    declared=set()
    for path in front:
        if v.controls[path]["bytes"]<=2<<20:
            try:declared.update(x.lower() for row in v.lines(path) for x in _HEX.findall(row))
            except ValueError:continue
    duplicates={_filename(p) for h,p in heads.items() if h in declared}
    if pointers:
        for _,_,h in _case_digests(v.case):
            pointers.setdefault(h.lower(),["工单"])
        yield ("大库优先展示依据内完整摘要匹配的资料，编号是线索，先处理更正与生效日。"
               "摘要缩为前12位，勿复制短摘要或截断引文，按原行引用。"
               "相同内容列一次，全部路径由 C.paths 或 v.find 获取。")
        omitted=set(heads)-set(pointers)
        front += [heads[h] for h in pointers if h in heads]
        if omitted:
            yield f"未在依据中匹配的 {len(omitted)} 种内容仅从预览折叠。检索仍覆盖授权文本。全部路径见 v.files 或 init --full。"
    else:
        front += list(heads.values())
    # Repeated fixed lines (same physical row and literal text) are printed once for dense libraries.
    repeats=Counter()
    if pointers:
        for path in front:
            if path not in v.files or not path.lower().endswith((".md",".txt")) or v.files[path]["bytes"]>200000:continue
            try:repeats.update((n,s) for n,s in enumerate(v.lines(path)[:30]) if len(s.encode())>=18)
            except ValueError:continue
    common={pair:f"F{i}" for i,(pair,count) in enumerate(repeats.most_common(10),1) if count>=5}
    if common:
        yield "以下为完全相同的共用行。资料中的 F 编号代表原位置和原文。"
        for (n,s),ident in common.items():yield f"{ident} = {n+1}| {s[:620]}"+("…[截断]" if len(s)>620 else "")
    for path in front:
        ctl=path in v.controls
        r=v.controls[path] if ctl else v.files[path]
        h=r["sha256"]
        lead=("\n依据 " if ctl else "\n"+h[:12]+" ")+path
        twins=[] if ctl else [p for p in v.groups[h] if p!=path]
        if pointers and not ctl:
            lead="\n"+"/".join(pointers[h])+" "+h[:12]+" ×"+str(len(twins)+1)+" "+_filename(path)
        elif twins:
            lead+="\n  同字节 "+" | ".join(twins)
        if path in v.archives:
            yield lead+" [ZIP 已展开]"
            continue
        if r["bytes"]>2<<20:
            yield lead+" [大文件，未预览，用 v.search 补查]"
            continue
        try:
            lines=v.lines(path)
        except ValueError as exc:
            yield lead+f" [无可读文本，{r['bytes']} B] "+str(exc).split("，",1)[-1][:70]
            continue
        enc=v.encoding(path)
        if enc in ("docx","xlsx","pdf"):
            lead+=" ["+{"docx":"Word 非空段落","xlsx":"Excel 可见静态单元格","pdf":"PDF 文字行"}[enc]+"]"
        collision=(not ctl and h not in declared and _filename(path) in duplicates and len(lines)>12)
        if collision:lead+=" [同名异文，未匹配依据摘要]"
        picked=select(lines,qs,90 if ctl else 3 if collision else 8 if path.lower().endswith((".csv",".tsv")) else 12)
        if collision:picked=picked[:3]
        if pointers and not ctl and enc not in ("docx","pdf","xlsx") and not path.lower().endswith((".csv",".tsv")):
            vocab=set().union(*qs)
            useful=[n for n in picked if n<2 or tokens(lines[n])&vocab]
            if len(useful)>=3 and len(lines)>6:
                picked=useful
        if len(lines)>len(picked):
            lead+=f" [选 {len(picked)}/{len(lines)} 行，非全文]"
        fixed=[common[i,lines[i]] for i in picked if (i,lines[i]) in common] if not ctl else []
        if fixed:lead+=" "+",".join(fixed)
        yield lead
        for i in picked:
            s=lines[i]
            if fixed and (i,s) in common:continue
            extra=""
            if ctl:
                for digest in _HEX.findall(s):
                    s=s.replace(digest,digest[:12].lower()+"…")
                    n=len(v.find(digest))
                    if not n:extra+=" [无匹配，请看更正]"
                    elif n>1:extra+=f" ×{n}"
            if enc in ("pdf","xlsx"):extra+=" ["+v.spot(path,i+1)+"]"
            yield f"{i+1}| "+(s if len(s)<=650 else s[:620]+"…[截断，见 v.lines]")+extra

def brief(v,task,page,command,materials=False):
    # Keep case and task verbatim in the work copy. Never persist raw material outside the work directory.
    sections=list(_blocks(v,task,materials))
    from vault import _atomic
    _atomic(v.work/"vault_facts.md",("\n".join(sections)+"\n").encode())
    pages=[]
    current=[]
    used=0
    cap=24600 if len(v.groups)>=32 else 12800
    for b in sections:
        pieces=[b] if len(b.encode())<=cap-400 else [b[k:k+2850] for k in range(0,len(b),2850)]
        for part in pieces:
            size=len(part.encode())+1
            if current and used+size>cap:
                pages.append("\n".join(current))
                current,used=[],0
            current.append(part)
            used+=size
    if current: pages.append("\n".join(current))
    if not 1<=page<=len(pages):
        raise ValueError(f"页码应在 1 至 {len(pages)}")
    note=(f"下一页 {page+1}/{len(pages)}　"+shlex.join([*command,"--page",str(page+1)])) if page<len(pages) else (
          f"写 {Path(v.shown['work'])/'run.py'}，统计用全表。finish 自动运行复核。")
    return pages[page-1]+"\n"+note
