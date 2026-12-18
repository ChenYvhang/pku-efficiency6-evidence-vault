"""Audited aggregates for delimited research records. Embedded in the offline verifier."""
import csv, hashlib, io, json, re
from fractions import Fraction
from decimal import Decimal, localcontext
from datetime import date, datetime, timezone
from collections import defaultdict
from statistics import median
from math import isqrt

def _ensure(ok,msg):
    if not ok:raise ValueError(msg)

def _fraction(s):
    if isinstance(s,Fraction):return s
    s=str(s).strip().replace("−","-")
    _ensure(len(s)<=64 and re.fullmatch(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?",s),f"{s[:24]!r} 不是独立数值。明确指定缺测符或选对列")
    d=Decimal(s)
    _ensure(abs(d.adjusted())<=100 and abs(d.as_tuple().exponent)<=150,"超出可复核数值范围")
    return Fraction(d)

def _decimal(x):
    with localcontext() as c:
        c.prec=64
        return Decimal(x.numerator)/Decimal(x.denominator)

def _shown(x):
    d=_decimal(x)
    return str(d.quantize(1)) if d==d.to_integral_value() and abs(d)<10**18 else format(d,".14g")

def _round_ratio(value,places):
    _ensure(places is None or type(places)==int and 0<=places<=15,"places 须为 0 到 15 的整数")
    if places is None:
        _ensure(value.denominator==1,"非整数答案须给 places")
        places=0
    q,r=divmod(abs(value.numerator)*10**places,value.denominator)
    q+=int(2*r>=value.denominator)
    s=str(q).zfill(places+1)
    s=(("-" if value<0 and q else "")+(s[:-places]+"."+s[-places:] if places else s))
    d=Decimal(s)
    _ensure(abs(d.adjusted())<=120,"量级过大")
    number=int(d) if d==d.to_integral_value() else float(d)
    _ensure(Decimal(str(number))==d,"结果超出 JSON 数值可保真范围")
    return number,s

def _segments(ns):
    ranges=[]
    for n in ns:
        _ensure(type(n)==int and n>=1 and (not ranges or n>ranges[-1][1]),"按原始顺序提供不重复的正行号")
        if ranges and n==ranges[-1][1]+1:ranges[-1][1]=n
        else:ranges.append([n,n])
    return ranges

def _clock(s):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}",s):
        return "date",Fraction(date.fromisoformat(s).toordinal())
    if re.match(r"^\d{4}-\d\d-\d\d[T ]",s):
        _ensure(re.fullmatch(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:[0-5]\d)",s)
                and not s.endswith("-00:00"),"时间戳须有已知 UTC 偏移")
        stamp=datetime.fromisoformat(s.replace("Z","+00:00"))-datetime(1970,1,1,tzinfo=timezone.utc)
        return "seconds",Fraction(stamp.days*86400+stamp.seconds)+Fraction(stamp.microseconds,1000000)
    return "number",_fraction(s)

class SheetBook:
    """An address index over visible static cells. It never reads cached formula results."""
    def __init__(self,lines,spots):
        self.lines=lines
        self.spots=spots
        self.pages={}
        self.by_address={}
        self.prepared={}
        _ensure(len(lines)==len(spots),"工作簿地址数量异常")
        for i,a in enumerate(spots,1):
            tab,_,cell=a.rpartition("!")
            match=re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})",cell)
            _ensure(tab and match and a not in self.by_address,"工作表地址缺失或重复")
            self.by_address[a]=i
            self.pages.setdefault(tab,{}).setdefault(int(match[2]),{})[match[1]]=i
    def table(self,sheet,header=None):
        if sheet is None and len(self.pages)==1:sheet=next(iter(self.pages))
        _ensure(sheet in self.pages,"请指定工作表 sheet，可用 "+str(list(self.pages)[:12]))
        page=self.pages[sheet]
        if header is None:header=min(page)
        _ensure(type(header)==int and header in page,"表头请用实际 Excel 行号")
        if (sheet,header) not in self.prepared:
            cells=page[header]
            keys=sorted(cells,key=lambda k:(len(k),k))
            headings={self.lines[cells[k]-1].strip():k for k in keys}
            _ensure(all(headings) and len(headings)==len(keys),"工作表表头为空或重复")
            rows=[]
            for i in sorted(page):
                if i<=header:continue
                row=page[i]
                _ensure(row.keys()<=cells.keys(),f"第 {i} 行存在表头外的格，请检查表头位置")
                rows.append((i,{k:(self.lines[row[c]-1].strip() if c in row else "") for k,c in headings.items()}))
            self.prepared[sheet,header]=headings,rows
        headings,rows=self.prepared[sheet,header]
        return sheet,header,headings,rows
    def anchors(self,s,row_ids):
        tab,header,cols,_=self.table(s["sheet"],s["header"])
        fields={s["field"],s["clock"],s["weight"],*s["where"],*s["key"],*s["by"]}-{None}
        if s["distinct"] or not fields:fields=set(cols)
        ids=[]
        for n in sorted(row_ids):
            mapping=self.pages[tab][n]
            taken=[mapping[col] for k,col in cols.items() if k in fields and col in mapping]
            if not taken:taken=[min(mapping.values())]
            ids.extend(taken)
        return ids

def _scan_metric(lines,spec):
    head=spec["header"]
    if isinstance(lines,SheetBook):
        _,_,columns,rows=lines.table(spec["sheet"],head)
        required=set(spec["where"])|set(spec["by"])|set(spec["key"])
        required.update(k for k in (spec["field"],spec["weight"],spec["clock"]) if k is not None)
        _ensure(required<=columns.keys(),f"列名不符，核对 {list(columns)}")
        yield [head]
        for i,row in rows:yield i,i+1,i,row
        return
    _ensure(type(head)==int and 1<=head<=len(lines),"表头行超出原文")
    sep=spec["sep"]
    _ensure(sep in (",","\t",";","|"),"未知表格分隔符")
    rd=csv.reader(io.StringIO("\n".join(lines[head-1:])+"\n",newline=""),delimiter=sep,strict=True)
    try:
        columns=[c.strip() for c in next(rd)]
        _ensure(columns and all(columns) and len(set(columns))==len(columns),"空列名或表头重复")
        required=set(spec["where"])|set(spec["by"])|set(spec["key"])
        required.update(k for k in (spec["field"],spec["weight"],spec["clock"]) if k is not None)
        _ensure(required<=set(columns),f"核对列名，缺少 {sorted(required-set(columns))}")
        first=head+rd.line_num
        header=list(range(head,first))
        yield header
        for ordinal,row in enumerate(rd):
            n=first;first=head+rd.line_num
            if not row:continue
            _ensure(len(row)==len(columns),f"第 {n} 行列数与表头不符")
            yield n,first,ordinal,dict(zip(columns,(x.strip() for x in row)))
    except (csv.Error,StopIteration) as exc:
        raise ValueError("无法解析分隔表") from exc

def _rows_metric(lines,s):
    method=s["op"]
    _ensure(method in ("value","count","sum","sumsq","mean","pooled","median","min","max","sd","wmean","lag1","pairs","groups","unique","first"),"未知统计方法")
    _ensure(not s["by"] or method in ("mean","groups","count","pooled"),"分组仅支持 mean、pooled、count、groups")
    _ensure(type(s["distinct"]) is bool,"distinct 须为布尔值")
    _ensure(type(s["minimum"])==int and s["minimum"]>=1 and (s["minimum"]==1 or s["by"]),"minimum 需要 by 且须是正整数")
    _ensure(bool(s["weight"])==(method=="wmean"),"wmean 与 weight 必须配对")
    _ensure(isinstance(s["where"],dict) and all(isinstance(x,list) and x for x in s["where"].values()),"筛选集合不可为空")
    _ensure((method in ("lag1","pairs")) or (s["clock"] is None and s["step"] is None and not s["bridge"]),"时序选项仅用于 lag1 或 pairs")
    _ensure((s["clock"] is not None)==(s["step"] is not None),"请同时指定 clock 和 step")
    _ensure(method in ("count","first","groups") or s["field"],"除计数外须给字段")
    _ensure(method!="groups" or s["by"],"请指定分组字段")
    stream=_scan_metric(lines,s)
    head=next(stream)
    wanted=None
    if s["runs"] is not None:
        wanted=set()
        cap=max(lines.pages[s["sheet"]]) if isinstance(lines,SheetBook) else len(lines)
        for start,end in s["runs"]:
            _ensure(type(start)==type(end)==int and 1<=start<=end<=cap and (not wanted or start>last+1),"行段无效")
            wanted.update(range(start,end+1));last=end
        _ensure(bool(wanted),"选择为空，无从复算")
    selected=[];discarded=[];observed=set();keys=set();seen=set();duplicates=[]
    rows=defaultdict(list);missing=set(s["missing"])
    for n,end,order,record in stream:
        if wanted is not None:
            if n not in wanted:continue
            wanted.remove(n)
        if not all(record[k] in vs for k,vs in s["where"].items()):continue
        if s["distinct"]:
            values=tuple(record.values())
            if values in seen:
                duplicates.append(n);continue
            seen.add(values)
        value=record[s["field"]] if s["field"] is not None else "1"
        group=tuple(record[k] for k in s["by"])
        identity=tuple(record[k] for k in s["key"])
        if identity:
            _ensure(all(x and x not in missing for x in identity) and identity not in keys,f"第 {n} 行主键为空、缺失或重复")
            keys.add(identity)
        if group:
            _ensure(all(x and x not in missing for x in group),f"第 {n} 行组标识缺失")
            observed.add(group)
        if value in missing:
            discarded.append(n);continue
        _ensure(value!="",f"第 {n} 行空白未声明为缺测")
        x=_fraction(value) if method not in ("count","unique","groups","pairs","first") else value
        w=_fraction(record[s["weight"]]) if s["weight"] else Fraction(1)
        _ensure(w>0,"权重必须为正，不能静默丢弃")
        tick=_clock(record[s["clock"]]) if s["clock"] else ("sequence",Fraction(order))
        rows[group].append((n,end,x,w,tick))
    _ensure(not wanted,"存在非记录起始行，请核对所选行号")
    rejected=[]
    for group,group_rows in rows.items():
        if len(group_rows)<s["minimum"]:rejected.extend(x[0] for x in group_rows)
        else:selected.extend(group_rows)
    selected.sort(key=lambda x:x[0])
    _ensure(selected or method in ("count","unique","groups"),"无有效样本，请提供缺证说明")
    _ensure(selected or head,"缺少可引用来源")
    groups={g:xs for g,xs in rows.items() if len(xs)>=s["minimum"]}
    return head,selected,groups,discarded,sorted(rejected),len(observed),duplicates

def _metric_leaf(lines,s):
    head,records,blocks,excluded,below,num_groups,duplicates=_rows_metric(lines,s)
    op=s["op"];n=len(records)
    xs=[r[2] for r in records]
    total=lambda arr:sum(arr,Fraction())
    mean=lambda arr:total(arr)/len(arr)
    anchors=set(head);special=set();extra={}
    if n:special.update((0,n-1))
    def mark(lineset):anchors.update(lineset)
    for nums in (excluded,below,duplicates):
        if nums:anchors.update([nums[0],nums[-1]])
    if op=="count":p=Fraction(n);alt=sum(1 for r in records)
    elif op=="first":p=Fraction(records[0][0]);alt=min(r[0] for r in records)
    elif op=="unique":p=Fraction(len(set(xs)));alt=len(dict.fromkeys(xs))
    elif op=="groups":p=Fraction(len(blocks));alt=sum(len(t)>=s["minimum"] for t in blocks.values())
    elif op=="pairs" or op=="lag1":
        _ensure(n>1,"至少两条有效样本")
        scale=_fraction(s["step"]) if s["step"] is not None else Fraction(1)
        _ensure(scale>0 and len({r[-1][0] for r in records})==1,"时标单位混杂或步长非正")
        ticks=[r[-1][1] for r in records]
        _ensure(all(b>a for a,b in zip(ticks,ticks[1:])),"时间倒序或重复，请按时间核实")
        ok=[i for i in range(1,n) if ticks[i]-ticks[i-1]==scale]
        breaks=[i for i in range(1,n) if ticks[i]-ticks[i-1]!=scale]
        if breaks:special.update((breaks[0]-1,breaks[0]))
        use=list(range(1,n)) if s["bridge"] else ok
        extra.update(pairs=len(use),gaps=len(breaks),bridged=s["bridge"],unit=ticks and records[0][-1][0])
        if breaks:extra["first_break"]=[records[breaks[0]-1][0],records[breaks[0]][0]]
        if op=="pairs":p=Fraction(len(use));alt=(n-1 if s["bridge"] else n-1-len(breaks))
        else:
            center=mean(xs);den=total((x-center)**2 for x in xs)
            _ensure(use and den,"无有效相邻对或序列为常数")
            def corr(ids):return total((xs[i]-center)*(xs[i-1]-center) for i in ids)/den
            p=corr(use)
            cross=total(xs[i]*xs[i-1] for i in use)
            alt=(cross-center*total(xs[i]+xs[i-1] for i in use)+len(use)*center**2)/(total(x*x for x in xs)-n*center**2)
            if breaks:
                extra["alternative"]=_shown(corr(ok if s["bridge"] else range(1,n))) if (not s["bridge"] or ok) else None
                extra["alternative_label"]="仅连续时标" if s["bridge"] else "按保留顺序相邻"
    elif op=="value":
        _ensure(n==1,f"取单值实际选中 {n} 行");p=xs[0];alt=total(xs)
    elif op=="sumsq":
        p=total(q*q for q in xs)
        delta=xs[0]
        alt=total((q-delta)**2 for q in xs)+2*delta*total(xs)-n*delta*delta
    elif op=="sd":
        _ensure(n>1,"样本标准差至少需要两条记录")
        a=mean(xs);var=total((x-a)**2 for x in xs)/(n-1)
        _ensure(var==(total(x*x for x in xs)-n*a*a)/(n-1),"两个方差公式不一致")
        with localcontext() as ctx:
            ctx.prec=60
            p=Fraction((Decimal(var.numerator)/var.denominator).sqrt())
        # An independent integer enclosure guards the square-root step.
        scale=10**45
        lower=isqrt(var.numerator*scale**2//var.denominator)
        _ensure(abs(p-Fraction(lower,scale))<=max(Fraction(1,scale),abs(p)/10**50),"平方根与整型区间不一致")
        alt=p
        extra["variance"]=str(var)
    elif op=="median":
        p=median(xs);ordered=sorted(xs,reverse=True)
        alt=(ordered[(n-1)//2]+ordered[n//2])/2
    elif op in ("min","max"):
        p=(min if op=="min" else max)(xs)
        ids=[i for i,x in enumerate(xs) if x==p]
        special.update([ids[0],ids[-1]])
        extra["ties"]=[records[i][0] for i in ids]
        alt=sorted(xs)[0 if op=="min" else -1]
    elif op=="mean" and s["by"]:
        p=mean([mean([x[2] for x in rs]) for rs in blocks.values()])
        alt=total(x[2]/len(rs)/len(blocks) for rs in blocks.values() for x in rs)
        extra.update(alternative=_shown(mean(xs)),alternative_label="合并行均值")
        strict=[mean([x[2] for x in rs]) for rs in blocks.values() if len(rs)>s["minimum"]]
        extra.update(stricter_value=_shown(mean(strict)) if strict else None,stricter_groups=len(strict))
    elif op=="wmean":
        weights=[x[3] for x in records]
        p=total(x*w for x,w in zip(xs,weights))/total(weights)
        alt=xs[0]+total((x-xs[0])*w for x,w in zip(xs,weights))/total(weights)
        extra.update(weight_sum=str(total(weights)),alternative=_shown(mean(xs)),alternative_label="等权均值")
    else:
        p=total(xs) if op=="sum" else mean(xs)
        alt=n*xs[0]+total(x-xs[0] for x in xs)
        if op in ("mean","pooled"):alt/=n
    _ensure(p==alt,"交叉计算不一致")
    for i in special:mark(range(records[i][0],records[i][1]))
    rows=[r[0] for r in records]
    token=hashlib.sha256(json.dumps([[r[0],str(r[2]),str(r[3]),str(r[4])] for r in records],
            ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    detail=dict(n=n,used=_segments(rows),missing=_segments(excluded),missing_count=len(excluded),below=_segments(below),
                duplicates=_segments(duplicates),duplicate_count=len(duplicates),
                population=token,low_count=len(below),groups=len(blocks) if s["by"] else None,seen_groups=num_groups,
                **extra)
    if isinstance(lines,SheetBook):
        indices=lines.anchors(s,anchors)
        detail["addresses"]=[lines.spots[i-1] for i in indices]
        return p,indices,detail
    return p,[i for i in sorted(anchors) if lines[i-1].strip()],detail

def _formula(op,x,y):
    if op=="+":return x+y
    if op=="-":return x-y
    if op=="*":return x*y
    _ensure(op=="/" and y,"分母为零或运算符无效")
    return x/y

def metric_inputs(part):
    return part.get("tables") or [part]

def _linked(sources,tables,spec):
    """Read both original row domains. A match is a semi-join, never a Cartesian product."""
    from collections import Counter
    _ensure(len(tables)==2,"须给两个表范围")
    keys=spec["keys"];fields=spec["fields"];op=spec["op"]
    _ensure(op in ("in","out","first","same","changed") and bool(fields)==(op=="changed"),"比较列仅用于 changed")
    for names in (keys,fields):
        _ensure(type(names)==list and all(type(x)==str and x for x in names) and len(names)==len(set(names)),"键名须非空且唯一")
    _ensure(keys and type(spec["numeric"])==bool,"指定键与匹配类型")
    def build(t):
        data=sources[t["path"]]
        opts=dict(header=t["header"],sep=t["sep"],sheet=t["sheet"],key=keys+fields,where={},by=[],clock=None,field=None,weight=None,distinct=False)
        stream=_scan_metric(data,opts)
        head=next(stream)
        groups=defaultdict(list);items={};spans={}
        keep=None
        if t["runs"] is not None:
            keep=set();limit=max(data.pages[t["sheet"]]) if isinstance(data,SheetBook) else len(data)
            prev=-1
            for a,b in t["runs"]:
                _ensure(type(a)==type(b)==int and prev+1<a<=b<=limit,"行段有误")
                keep.update(range(a,b+1));prev=b
            _ensure(keep,"空行段无法证明筛选条件")
        for n,end,_,row in stream:
            if keep is not None:
                if n not in keep:continue
                keep.remove(n)
            vals=tuple(row[k] for k in keys)
            _ensure(all(vals),f"第 {n} 行有空键")
            if spec["numeric"]:vals=tuple(str(_fraction(k)) for k in vals)
            groups[vals].append(n);spans[n]=end
            items[n]=(vals,tuple(row[k] for k in fields))
        _ensure(not keep and items,"空表或行号不属于数据行")
        def witness(ns):
            ids=set(head)
            for n in [min(items),max(items),*ns]:ids.update(range(n,spans[n]))
            if isinstance(data,SheetBook):return data.anchors(opts,ids)
            return [n for n in sorted(ids) if data[n-1].strip()]
        return items,groups,witness
    left,a,wa=build(tables[0]);right,b,wb=build(tables[1])
    hits=[];pairs=[]
    for n,(key,values) in left.items():
        present=key in b
        if op=="changed" and present:
            _ensure(len(a[key])==len(b[key])==1,"同键多行，不能唯一配对")
            present=values!=right[b[key][0]][1]
        if (not present if op=="out" else present):
            hits.append(n)
            if key in b:pairs.append((n,b[key][0]))
    if op=="same":
        bag=lambda group:{k:len(v) for k,v in group.items()}
        result=int(bag(a)==bag(b))
        _ensure(result==int(Counter(x[0] for x in left.values())==Counter(x[0] for x in right.values())),"多重集合不一致")
    elif op=="first":
        _ensure(hits,"没有首个命中，按缺证处理")
        result=hits[0]
    else:
        result=len(hits)
        if op=="changed":
            alt=sum(left[a[k][0]][1]!=right[b[k][0]][1] for k in a.keys() & b.keys())
        else:alt=sum(len(v) for k,v in a.items() if (k in b)==(op=="in"))
        _ensure(alt==result,"匹配条数核对失败")
    detail=dict(n=len(hits),left=len(left),right=len(right),used=_segments(hits),first_pair=pairs[0] if pairs else None,
                population=hashlib.sha256(json.dumps([list(left.items()),list(right.items()),hits],ensure_ascii=False,separators=(",",":")).encode()).hexdigest())
    if pairs:detail["first_pair"]=list(pairs[0])
    return Fraction(result),[wa(hits[:1]+hits[-1:]),wb([m for _,m in pairs[:1]+pairs[-1:]])],detail

def relation_metric(v,left,right,keys,op,rows,other,fields,numeric):
    def names(s):return [s] if type(s)==str else list(s)
    spec=dict(op=op,keys=names(keys),fields=names(fields),numeric=numeric)
    sources={};tabs=[]
    for ident,ns in [(left,rows),(right,other)]:
        ref,sheet=ident if isinstance(ident,tuple) else (ident,None)
        path=v.path(ref);enc=v.encoding(path)
        if enc=="xlsx":
            data=v._book(path);sheet,h,_,_=data.table(sheet);sep=None
        else:
            _ensure(sheet is None and enc not in ("docx","pdf"),"请指定分隔表或 Excel 工作表")
            data=v.lines(path)
            h=next((n for n,s in enumerate(data,1) if s.strip() and not s.lstrip().startswith("#")),None)
            _ensure(h is not None,"缺少表头")
            sep=v._delimiter(path,data[h-1])
        sources[path]=data
        tabs.append(dict(path=path,sha256=v._sha(path),doc_id=ref if ref in v.registry else None,
                         header=h,sheet=sheet,sep=sep,runs=None if ns is None else _segments(ns)))
    z,locations,info=_linked(sources,tabs,spec)
    citations=[]
    for t,ns in zip(tabs,locations):
        t["lines"]=ns
        for i in ns:
            c=v.cite(t["path"],line=i,doc_id=t["doc_id"])
            if t["sheet"] is not None:c["cell"]=sources[t["path"]].spots[i-1]
            if c not in citations:citations.append(c)
            t["doc_id"]=c["doc_id"]
    part=dict(path=tabs[0]["path"],tables=tabs,metric=spec,details=info,raw=_shown(z),exact=str(z),
              lines=locations[0],column="/".join(spec["keys"]),selector={})
    return Metric(v,("leaf",part,citations))


def _pretty_part(p):
    s=p["metric"];d=p["details"]
    if "tables" in p:
        labels={"in":"左表命中行数","out":"左表未命中行数","same":"键及次数相同为1","first":"左表首个命中行号","changed":"唯一配对的变更数"}
        u,w=[(x.get("doc_id") or x["path"])+("!"+x["sheet"] if x["sheet"] else "") for x in p["tables"]]
        return f"{u} 与 {w} 按 {'/'.join(s['keys'])} "+("数值" if s['numeric'] else "文本")+"匹配，"+labels[s['op']]+(" "+"/".join(s["fields"]) if s["fields"] else "")
    f=s["field"] or "记录"
    labels={"value":"单值","mean":"均值","pooled":"合并行均值","min":"最小","max":"最大","sum":"合计","sumsq":"平方和","median":"中位数",
            "first":"首个物理行号","count":"个数","sd":"样本标准差","groups":"有效组数","lag1":"一阶自相关","pairs":"相邻对数",
            "wmean":"加权均值","unique":"唯一值个数"}
    details=[f"n={d['n']}"]
    if s.get("sheet"):details.append("表 "+s["sheet"])
    if s['where']:details.append("，".join(k+"="+"/".join(v) for k,v in s["where"].items()))
    if s["by"]:details.append(f"按 {'/'.join(s['by'])} 分组，至少 {s['minimum']} 条，{d['groups']}/{d['seen_groups']} 组合格")
    if s["weight"]:details.append("权重列 "+s["weight"])
    if d["missing_count"]:details.append("排除缺失 "+str(d["missing_count"]))
    if s["distinct"]:details.append("按全行字段去重 "+str(d["duplicate_count"])+" 条")
    if s["op"] in ("lag1","pairs"):
        tick=s["clock"] or "原记录序号"
        details.append(f"{tick} 步长 {s['step'] or 1}，断点 {d['gaps']}，配对 {d['pairs']}，"+("允许跨缺口" if s["bridge"] else "不跨缺口"))
    return f"{f}{labels[s['op']]}（"+"，".join(details)+"）"

def _recipe_eval(expr,parts):
    def visit(x,depth):
        _ensure(depth<=32 and type(x)==list and x,"表达式结构不合法")
        k=x[0]
        if k=="source":
            _ensure(len(x)==2 and x[1] in parts,"未知变量")
            p=parts[x[1]]
            return Fraction(p["exact"]),x[1]
        if k=="literal":
            _ensure(len(x)==3 and all(re.fullmatch(r"-?\d{1,180}",z) for z in x[1:]) and int(x[2])>0,"常数不合法")
            f=Fraction(int(x[1]),int(x[2]))
            return f,("("+str(f)+")" if f<0 or f.denominator!=1 else str(f))
        _ensure(len(x)==3,"表达式不完整")
        a,t=visit(x[1],depth+1);b,u=visit(x[2],depth+1)
        return _formula(k,a,b),"("+t+" "+k+" "+u+")"
    return visit(expr,0)

def _recipe_render(tree,parts,places):
    exact,expr=_recipe_eval(tree,parts)
    value,printed=_round_ratio(exact,places)
    display="，".join(f"{key} 为 {_pretty_part(part)} ≈ {part['raw']}" for key,part in parts.items())
    return value,display+"。"+expr+" = "+printed,expr

def recheck_metric(trace,result,sources):
    key,i,field=trace["answer_at"]
    _,j,sub,index=trace["claim_at"]
    _ensure(key=="answers" and i==j and sub=="claims" and field=="value","题目位置不一致")
    a=result[key][i];c=a[sub][index]
    _ensure(str(a["id"])==trace["question"] and a["status"]=="answered","题号或状态变化")
    for name,p in trace["parts"].items():
        if "tables" in p:
            number,anchors,detail=_linked(sources,p["tables"],p["metric"])
            _ensure(str(number)==p["exact"] and _shown(number)==p["raw"] and detail==p["details"],"跨表样本或结果变动")
            _ensure(p["lines"]==anchors[0] and p["path"]==p["tables"][0]["path"] and p["column"]=="/".join(p["metric"]["keys"]) and not p["selector"],"跨表展示信息变动")
            for t,ns in zip(p["tables"],anchors):
                data=sources[t["path"]]
                _ensure(ns==t["lines"] and isinstance(data,SheetBook)==(t["sheet"] is not None),"跨表定位变化")
                raw=data.lines if isinstance(data,SheetBook) else data
                for n in ns:
                    _ensure(any(o.get("path")==t["path"] and o.get("line")==n and o.get("quote")==raw[n-1].strip()
                        and (not isinstance(data,SheetBook) or o.get("cell")==data.spots[n-1])
                        and o.get("sha256")==t["sha256"] and o.get("doc_id")==t["doc_id"] for o in c["citations"]),"跨表证据缺失")
            continue
        lines=sources[p["path"]]
        number,ns,detail=_metric_leaf(lines,p["metric"])
        _ensure(number==Fraction(p["exact"]) and _shown(number)==p["raw"],f"{name} 原始结果变动")
        _ensure(detail==p["details"] and ns==p["lines"],f"{name} 样本、分组或配对变化")
        _ensure(p["column"]==(p["metric"]["field"] or "记录") and p["selector"]==p["metric"]["where"],"展示字段或筛选有变")
        cells=isinstance(lines,SheetBook)
        original=lines.lines if cells else lines
        for n in ns:
            _ensure(any(o.get("path")==p["path"] and o.get("line")==n and o.get("quote")==original[n-1].strip()
                 and (not cells or o.get("cell")==lines.spots[n-1])
                 and o.get("sha256")==p["sha256"] and o.get("doc_id")==p["doc_id"] for o in c["citations"]),
                 f"{name} 缺少表头、端点或关键行引文")
    def variables(t):
        if t[0]=="source":return {t[1]}
        if t[0]=="literal":return set()
        return variables(t[1])|variables(t[2])
    _ensure(trace["parts"] and variables(trace["tree"])==set(trace["parts"]),"算式没有绑定全部变量")
    value,text,expr=_recipe_render(trace["tree"],trace["parts"],trace["places"])
    _ensure(trace["expr"]==expr and c["text"]==text,"算式或文字不一致")
    _ensure(type(a[field]) in (int,float) and Decimal(str(a[field]))==Decimal(str(value)),"复算结果与交付值不符")
    return True

class Metric:
    """Keep a replayable tree while allowing ordinary arithmetic with metrics and exact constants."""
    def __init__(self,owner,tree):
        self.owner,self.tree=owner,tree

    @classmethod
    def leaf(cls,v,ref,field,op="mean",*,where=None,rows=None,missing=(),by=None,minimum=1,
             weight=None,key=None,clock=None,step=None,bridge=False,header=None,delimiter=None,historical=False,distinct=False,sheet=None):
        path=v.path(ref)
        _ensure(v.encoding(path) not in ("docx","pdf"),"m 读取带表头的工作表或分隔表，其他资料用 v.number")
        lines=v.lines(path)
        book=v._book(path) if v.encoding(path)=="xlsx" else None
        if book:
            _ensure(delimiter is None,"工作簿不使用分隔符")
            sheet,header,_,_=book.table(sheet,header)
        else:
            _ensure(sheet is None,"只有工作簿使用 sheet")
            if header is None:header=next((i for i,x in enumerate(lines,1) if x.strip() and not x.lstrip().startswith("#")),None)
        def names(x):return [] if x is None else [x] if isinstance(x,str) else list(x)
        def strs(x):
            options=list(x) if isinstance(x,(list,tuple,set,frozenset)) else [x]
            return sorted(set(str(y).strip() for y in options))
        _ensure(type(bridge)==bool,"bridge 需要布尔值")
        _ensure(isinstance(where or {},dict),"where 应为等值条件字典")
        spec=dict(field=field,op=op,where={k:strs(v) for k,v in (where or {}).items()},
                  runs=_segments(rows) if rows is not None else None,missing=strs(missing),by=names(by),
                  minimum=minimum,key=names(key),clock=clock,step=str(step) if step is not None else None,bridge=bridge,distinct=distinct,
                  weight=weight,header=header,sep=delimiter or (v._delimiter(path,lines[header-1])
                       if type(header)==int and 1<=header<=len(lines) else ","))
        if book:spec.update(sheet=sheet,sep=None)
        number,ns,info=_metric_leaf(book or lines,spec)
        doc=ref if ref in v.registry else None
        citations=[v.cite(path,line=i,historical=historical,doc_id=doc) for i in ns]
        if book:
            for i,c in zip(ns,citations):c["cell"]=book.spots[i-1]
        part=dict(path=path,sha256=v._sha(path),doc_id=citations[0]["doc_id"],metric=spec,details=info,
                  raw=_shown(number),exact=str(number),lines=ns,column=field or "记录",selector=spec["where"])
        return cls(v,("leaf",part,citations))
    def build(self,places):
        parts={};refs=[];leaves={}
        def visit(t,level):
            _ensure(level<32,"公式过长")
            if t[0]=="literal":return list(t)
            if t[0]=="leaf":
                if id(t) not in leaves:
                    label="x"+str(len(parts)+1)
                    parts[label]=t[1];leaves[id(t)]=label
                    for r in t[2]:
                        if r not in refs:refs.append(dict(r))
                return ["source",leaves[id(t)]]
            return [t[0],visit(t[1],level+1),visit(t[2],level+1)]
        tree=visit(self.tree,0)
        value,text,expr=_recipe_render(tree,parts,places)
        return value,dict(text=text,citations=refs),dict(kind="metric",parts=parts,tree=tree,expr=expr,places=places,unit="")
    def pair(self,other,op,reverse=False):
        if isinstance(other,Metric):
            _ensure(other.owner is self.owner,"不同输入快照不能混算")
            rhs=other.tree
        else:
            k=_fraction(other)
            rhs=("literal",str(k.numerator),str(k.denominator))
        return Metric(self.owner,(op,rhs,self.tree) if reverse else (op,self.tree,rhs))
    def __add__(self,b):return self.pair(b,"+")
    __radd__=__add__
    def __sub__(self,b):return self.pair(b,"-")
    def __rsub__(self,b):return self.pair(b,"-",True)
    def __mul__(self,b):return self.pair(b,"*")
    __rmul__=__mul__
    def __truediv__(self,b):return self.pair(b,"/")
    def __rtruediv__(self,b):return self.pair(b,"/",True)
    def __neg__(self):return self.pair(-1,"*")
    def _amount(self):
        def ev(t):
            if t[0]=="leaf":return Fraction(t[1]["exact"])
            if t[0]=="literal":return Fraction(int(t[1]),int(t[2]))
            return _formula(t[0],ev(t[1]),ev(t[2]))
        return ev(self.tree)
    @property
    def value(self):
        return _decimal(self._amount())
    @property
    def info(self):
        _ensure(self.tree[0]=="leaf","info 属于单项指标")
        return json.loads(json.dumps(self.tree[1]["details"]))
    def __repr__(self):
        return "<Metric "+format(self.value,".14g")+">"
    def __format__(self,fmt):
        if re.fullmatch(r"\.\d{1,2}f",fmt):
            return _round_ratio(self._amount(),int(fmt[1:-1]))[1]
        return format(self.value,fmt)
    def __bool__(self):raise TypeError("请显式比较 .value，避免误判零值")

class Alignment:
    """Row numbers on each side. Tied keys are never silently paired."""
    def __init__(self,left,right,keys,fields=()):
        def columns(arg):
            values=(arg,) if isinstance(arg,str) else tuple(arg)
            _ensure(len(set(values))==len(values) and all(type(k)==str and k for k in values),"字段名须非空且唯一")
            return values
        ks,vals=columns(keys),columns(fields)
        _ensure(ks,"请提供匹配键")
        def index(records):
            out=defaultdict(list);ordered=[]
            for n,r in records:
                _ensure(all(a in r for a in ks+vals),"核对匹配键和比较列")
                key=tuple(r[k] for k in ks)
                _ensure(all(key),f"匹配键在第 {n} 行有空值")
                out[key].append((n,tuple(r[k] for k in vals)))
                ordered.append(key)
            return out,ordered
        l,x=index(left);r,y=index(right)
        self.left_only=[n for k in l if k not in r for n,_ in l[k]]
        self.right_only=[n for k in r if k not in l for n,_ in r[k]]
        self.matches=[];self.changed=[];self.ambiguous=[]
        for k in l:
            if k not in r:continue
            if len(l[k])!=1 or len(r[k])!=1:
                self.ambiguous.append(([i for i,_ in l[k]],[j for j,_ in r[k]]))
                continue
            (i,a),(j,b)=l[k][0],r[k][0]
            self.matches.append((i,j))
            if a!=b:self.changed.append((i,j))
        self.left_only.sort();self.right_only.sort()
        self.same_order=x==y
        self.same_bag=l.keys()==r.keys() and all(len(v)==len(r[k]) for k,v in l.items())
        self.keys=ks;self.fields=vals
        self.shared_instances=sum(min(len(v),len(r.get(k,()))) for k,v in l.items())
        self.n_left=len(x);self.n_right=len(y)
        self.unique_left=len(l);self.unique_right=len(r)
        def fingerprint(seq):
            return hashlib.sha256(json.dumps(seq,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        self.summary=dict(keys=list(ks),fields=list(vals),left=len(x),right=len(y),
            unique_left=len(l),unique_right=len(r),shared=self.shared_instances,
            same_order=self.same_order,same_bag=self.same_bag,only_left=len(self.left_only),only_right=len(self.right_only),
            paired=len(self.matches),changed=len(self.changed),ambiguous=len(self.ambiguous),
            left_bag=fingerprint(sorted(x)),right_bag=fingerprint(sorted(y)),
            pairs_hash=fingerprint([self.matches,self.changed,self.left_only,self.right_only,self.ambiguous]))
    def __repr__(self):
        return (f"<Alignment {self.n_left}/{self.n_right} same_bag={self.same_bag} "
                f"matched={len(self.matches)} ambiguous={len(self.ambiguous)} changed={len(self.changed)}>")

def align_source(source,spec):
    if isinstance(source,SheetBook):
        yield from source.table(spec["sheet"],spec["header"])[3]
    else:
        rows=_scan_metric(source,dict(header=spec["header"],sep=spec["sep"],where={},by=[],key=[],clock=None,field=None,weight=None))
        next(rows)
        for n,_,_,record in rows:yield n,record

def verify_alignment(spec,inputs):
    a,b=(align_source(inputs[t["path"]],t) for t in spec["sources"])
    x=spec["summary"]
    _ensure(Alignment(a,b,x["keys"],x["fields"]).summary==x,"匹配集合、同键冲突或版本差异变化")
