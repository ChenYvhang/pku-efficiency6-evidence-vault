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

def _scan_metric(lines,spec):
    head=spec["header"]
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
    _ensure(method in ("value","count","sum","mean","pooled","median","min","max","sd","wmean","lag1","pairs","groups","unique"),"未知统计方法")
    _ensure(not s["by"] or method in ("mean","groups","count","pooled"),"分组仅支持 mean、pooled、count、groups")
    _ensure(type(s["distinct"]) is bool,"distinct 须为布尔值")
    _ensure(type(s["minimum"])==int and s["minimum"]>=1 and (s["minimum"]==1 or s["by"]),"minimum 需要 by 且须是正整数")
    _ensure(bool(s["weight"])==(method=="wmean"),"wmean 与 weight 必须配对")
    _ensure(isinstance(s["where"],dict) and all(isinstance(x,list) and x for x in s["where"].values()),"筛选集合不可为空")
    _ensure((method in ("lag1","pairs")) or (s["clock"] is None and s["step"] is None and not s["bridge"]),"时序选项仅用于 lag1 或 pairs")
    _ensure((s["clock"] is not None)==(s["step"] is not None),"请同时指定 clock 和 step")
    _ensure(method=="count" or s["field"],"除计数外须给字段")
    _ensure(method!="groups" or s["by"],"请指定分组字段")
    stream=_scan_metric(lines,s)
    head=next(stream)
    wanted=None
    if s["runs"] is not None:
        wanted=set()
        for start,end in s["runs"]:
            _ensure(type(start)==type(end)==int and 1<=start<=end<=len(lines) and (not wanted or start>last+1),"行段无效")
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
        x=_fraction(value) if method not in ("count","unique","groups","pairs") else value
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
    return p,[i for i in sorted(anchors) if lines[i-1].strip()],detail

def _formula(op,x,y):
    if op=="+":return x+y
    if op=="-":return x-y
    if op=="*":return x*y
    _ensure(op=="/" and y,"分母为零或运算符无效")
    return x/y

def _pretty_part(p):
    s=p["metric"];d=p["details"];f=s["field"] or "记录"
    labels={"value":"单值","mean":"均值","pooled":"合并行均值","min":"最小","max":"最大","sum":"合计","median":"中位数",
            "count":"个数","sd":"样本标准差","groups":"有效组数","lag1":"一阶自相关","pairs":"相邻对数",
            "wmean":"加权均值","unique":"唯一值个数"}
    details=[f"n={d['n']}"]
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
        lines=sources[p["path"]]
        number,ns,detail=_metric_leaf(lines,p["metric"])
        _ensure(number==Fraction(p["exact"]) and _shown(number)==p["raw"],f"{name} 原始结果变动")
        _ensure(detail==p["details"] and ns==p["lines"],f"{name} 样本、分组或配对变化")
        for n in ns:
            _ensure(any(o.get("path")==p["path"] and o.get("line")==n and o.get("quote")==lines[n-1].strip()
                 and o.get("sha256")==p["sha256"] and o.get("doc_id")==p["doc_id"] for o in c["citations"]),
                 f"{name} 缺少表头、端点或关键行引文")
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
             weight=None,key=None,clock=None,step=None,bridge=False,header=None,delimiter=None,historical=False,distinct=False):
        path=v.path(ref)
        _ensure(v.encoding(path) not in ("xlsx","docx","pdf"),"m 读取带表头的分隔表，其他资料用 v.number")
        lines=v.lines(path)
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
        number,ns,info=_metric_leaf(lines,spec)
        doc=ref if ref in v.registry else None
        citations=[v.cite(path,line=i,historical=historical,doc_id=doc) for i in ns]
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
