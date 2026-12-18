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
    out.update(w.rstrip(".:/-") for w in tuple(out) if len(w.rstrip(".:/-"))>=2)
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

def rare_rows(lines,qs,limit=5):
    """Retain sparse lookup keys even far from a large table's header. Bound memory per key."""
    wanted=set().union(*qs) if qs else set()
    wanted={t for t in wanted if not t.startswith("@") and len(t)>=2}
    if not wanted:return []
    hits={}
    for i,line in enumerate(lines):
        for t in tokens(line)&wanted:
            group=hits.setdefault(t,[])
            if len(group)<=3:group.append(i)
    chosen=[]
    for size in (1,2,3):
        for q in qs:
            for t in sorted(q&wanted):
                if len(hits.get(t,[]))==size:
                    chosen.extend(i for i in hits[t] if i not in chosen)
                    if len(chosen)>=limit:return sorted(chosen[:limit])
    return sorted(chosen)

def _case_text(case):
    """Losslessly factor repeated question strings; retain every ID and any additional fields."""
    qs=case.get("questions")
    compact=lambda x:json.dumps(x,ensure_ascii=False,separators=(",",":"))
    if isinstance(qs,list) and len(qs)>=8 and all(isinstance(q,dict) and set(q)=={"id","question"}
            and isinstance(q["id"],str) and q["id"] and isinstance(q["question"],str)
            and q["question"].startswith(q["id"]) for q in qs):
        tails={q["question"][len(q["id"]):] for q in qs}
        if len(tails)==1:
            prefix=compact({k:v for k,v in case.items() if k!="questions"})
            return prefix+"\nquestions 同式展开，每项 {id,question}，question = id + "+compact(next(iter(tails)))+"，id 依次 "+compact([q["id"] for q in qs])
    return compact(case)

def _blocks(v,task,materials=False,partial=None,desk=False):
    yield "【evidence-vault init】n|原位置，摘要为前缀。"+(" 仅材料，工单未读加 --job。" if materials and desk else "")
    if not materials:
        if task.strip() and partial!="case":
            yield "task.md\n"+task.strip()
        if partial!="task":yield "case.json\n"+_case_text(v.case)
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
    schemas={}
    annotations={}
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
        tabular=path.lower().endswith((".csv",".tsv"))
        if r["bytes"]>(8<<20 if tabular else 2<<20):
            yield lead+" [大文件，未预览，用 v.search 补查]"
            continue
        try:
            lines=v.lines(path)
        except ValueError as exc:
            yield lead+f" [无可读文本，{r['bytes']} B] "+str(exc).split("，",1)[-1][:70]
            continue
        enc=v.encoding(path)
        if not ctl and tabular and len(lines)>48 and not (h not in declared and _filename(path) in duplicates):
            first=next((n for n,s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")),None)
            if first is not None:
                key=lines[first]
                yield lead+f" [{enc}，{len(lines)} 行，非全文]"
                if first>3:
                    parts=[]
                    for n,s in enumerate(lines[:first],1):
                        s=s.strip()
                        if not s.startswith("#") or len(s.strip("# -\t="))<3:continue
                        if "@" in s:continue
                        if s in annotations:
                            old=annotations[s]
                            if parts and parts[-1][0]==old[0] and parts[-1][2]+1==n and parts[-1][4]+1==old[1]:
                                parts[-1][2]=n;parts[-1][4]=old[1]
                            else:parts.append([old[0],n,n,old[1],old[1]])
                        else:
                            parts.append([None,n,n,s[:165],n])
                            annotations[s]=(_filename(path),n)
                    if parts:
                        selected=parts if len(parts)<=12 else parts[-12:]
                        for original,a,b,x,y in selected:
                            if original:
                                yield f"{a}-{b}| 同 {original} 行{x}-{y}"
                            else:yield f"{a}| {x}"
                if key in schemas:
                    yield f"{first+1}| 同表头 "+schemas[key]
                else:
                    schemas[key]=_filename(path)
                    yield f"{first+1}| "+(key if len(key)<620 else key[:600]+"…")
                sample=next((n for n in range(first+1,len(lines)) if lines[n].strip()),None)
                if sample is not None:
                    yield f"{sample+1}| "+(lines[sample] if len(lines[sample])<210 else lines[sample][:190]+"…")
                for i in rare_rows(lines,qs):
                    if i>first and i!=sample:yield f"{i+1}| "+(lines[i] if len(lines[i])<=210 else lines[i][:190]+"…")
                continue
        if desk and not ctl and not tabular and enc not in ("docx","xlsx","pdf") and len(lines)>=7:
            bibliography=next((j for j,value in enumerate(lines) if re.fullmatch(
                r"\s*(?:references|bibliography|relevant papers to cite|参考文献)\s*[:：]?\s*",value,re.I)),None)
            if bibliography and bibliography<=10 and not any(t in str(v.case.get("questions",[])).lower() for t in ("doi","论文题目","作者","参考文献","author","citation")):
                yield lead+f" [文献表从第 {bibliography+1} 行起，省略其后内容]"
                for ix,s in enumerate(lines[:bibliography],1):
                    if not s.strip():continue
                    # In a long introductory paragraph retain both ends, with an explicit cut.
                    yield f"{ix}| "+(s if len(s)<=236 else s[:144]+"…[中略]…"+s[-72:])
                continue
        if not ctl and len(lines)>30 and enc not in ("docx","xlsx","pdf"):
            numeric=re.compile(r"\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?\s*$")
            last=len(lines)
            while last and not lines[last-1].strip():last-=1
            start=last
            while start and numeric.fullmatch(lines[start-1]):start-=1
            if last-start>=25:
                yield lead+f" [连续数列 {start+1}..{last}，{last-start} 项，首末 {lines[start].strip()} / {lines[last-1].strip()}]"
                relevant=set(select(lines[:start],qs,6))
                relevant.update(i for i,s in enumerate(lines[:start]) if re.search(r"(?i)\b(?:range|lines?|rows?|samples?/s|per second|interval)\b",s))
                for i in sorted(relevant)[:10]:
                    if lines[i].strip() and set(lines[i].strip())!={"-"}:yield f"{i+1}| "+lines[i].strip()[:180]
                continue
        if enc=="xlsx":
            from records import grids,_column_index
            try:
                tabs=grids(v._locations[(h,Path(path).suffix.casefold())])
            except ValueError as exc:
                yield lead+" [表格地址异常] "+str(exc)
                continue
            yield lead+" [xlsx 可见静态值，左侧是工作表行号]"
            if desk:yield 'v.sheets(编号) 列表。scan 和 m 加 sheet="表名"。引用 (编号,"表名!E1","表名!E2") 自动带 cell。'
            shown_headers={}
            for tab,rs in tabs.items():
                ids=sorted(rs)
                if desk and len(ids)>24:
                    signature=tuple((k,lines[n-1]) for k,n in rs[ids[0]].items())
                    if signature in shown_headers and len(signature)>1:
                        yield f" {tab}，{len(ids)} 行，首行字段同 {shown_headers[signature]}"
                        continue
                    shown_headers[signature]=tab
                yield f" {tab}，{len(ids)} 行"+("，节选" if len(ids)>6 else "")
                selected=ids if len(ids)<=6 else ids[:3 if desk else 4]+[ids[-1]]
                for n in selected:
                    row=rs[n]
                    body=" ".join(k+"="+lines[row[k]-1] for k in sorted(row,key=_column_index))
                    yield f" {n}| "+(body if len(body)<=330 else body[:325]+"…")
            continue
        if enc in ("docx","xlsx","pdf"):
            lead+=" ["+{"docx":"Word 非空段落","xlsx":"Excel 可见静态单元格","pdf":"PDF 文字行"}[enc]+"]"
        collision=(not ctl and h not in declared and _filename(path) in duplicates and len(lines)>12)
        if collision:lead+=" [同名异文，未匹配依据摘要]"
        size=90 if ctl else 3 if collision else 8 if tabular else 12
        if tabular and len(lines)>(20 if ctl else 10):
            size=12 if ctl else 5
        picked=select(lines,qs,size)
        if tabular and not collision and len(lines)>size:
            first=next((i for i,s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")),None)
            if first is not None:
                picked=sorted({*picked,first,*([first+1] if first+1<len(lines) else [])})
                picked=[n for n in picked if lines[n].strip()]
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
            limit=300 if tabular and not ctl else 650
            yield f"{i+1}| "+(s if len(s)<=limit else s[:limit-20]+"…[截断，见 v.lines]")+extra

def brief(v,task,page,command,materials=False,*,partial=None,desk=False):
    # Keep case and task verbatim in the work copy. Never persist raw material outside the work directory.
    sections=list(_blocks(v,task,materials,partial,desk))
    if desk:
        paths=[p for p in v.files if p.lower().endswith((".csv",".tsv",".xlsx"))]
        if len(paths)>1 or any(p.lower().endswith(".xlsx") for p in paths):
            sections.append("跨表用 v.match(left,right,keys,op,rows=左行,other=右行)，两侧给编号或 (编号,表名)，行可省。按键列列表精确匹配。in/out 计左侧命中/未命中行数，first 首命中行，same 比键含次数返回 1 或 0。changed 加 fields=比较列列表，限唯一配对。")
        if paths:sections.append("rows 传升序物理行号，where 传等值字典。m 可加 by=组列，mean 先组内再组间等权，pooled 合并行。sd 为样本标准差。对同一批达标样本做比较时，先明确筛选行号再传给各算式。")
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
          f"下一步：写 {Path(v.shown['work'])/'run.py'} 并运行。数据按全表计算，交付自动复核。")
    if desk and page==len(pages):
        note=f"直接写 {Path(v.shown['work'])/'run.py'} 并运行。脚本内断言，按 done 摘要交付。"
    return pages[page-1]+"\n"+note
