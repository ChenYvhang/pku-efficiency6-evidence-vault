"""Decimal calculations over cited observations. The same functions travel with the offline verifier."""
import ast
import csv
import hashlib
import json
import io
import math
import re
from metrology import measured
from decimal import Decimal, DecimalException, localcontext, ROUND_HALF_UP
from datetime import datetime, timezone
from typing import NamedTuple

class Reading(NamedTuple):
    raw: str
    citations: list
    source: dict

    @property
    def count(self):
        return self.source.get("count",1)

    @property
    def winners(self):
        return self.source.get("winners",[])[:]

    @property
    def weight_sum(self):
        return self.source.get("weight_sum")

class Derived(NamedTuple):
    value: object
    claim: dict

def require(test, msg):
    if not test:
        raise ValueError(msg)

def instant(value):
    """Compare instants, not local clock strings. Require an explicit UTC offset on both sides."""
    value=str(value).strip()
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:[Zz]|[-+]\d{2}:\d{2})",value),
            "时间须为带 Z 或 ±HH:MM 的 ISO 日期时间")
    value=re.sub("[Zz]$","+00:00",value).replace(" ","T")
    require(int(value[-5:-3])<24 and int(value[-2:])<60 and not value.endswith("-00:00"),"时区偏移无效或未知")
    try:return datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError,OverflowError) as exc:raise ValueError("时间值无效") from exc

def _rows(lines,selector,col,delimiter,key=None,weight=None,window=None):
    """Read records once with their original physical row intervals and optional observation key."""
    require(isinstance(selector,dict),"筛选条件须为字典")
    if window is not None:
        require(isinstance(window,(list,tuple)) and len(window)==3 and isinstance(window[0],str),"window 需为 (时间列,起点,终点)")
        clock,lo_time,hi_time=window[0],instant(window[1]),instant(window[2])
        require(lo_time<hi_time,"时间窗起点必须早于终点")
    start = next((i for i, s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")), None)
    require(start is not None, "表中没有标题行")
    reader = csv.reader(io.StringIO("\n".join(lines[start:]) + "\n", newline=""), delimiter=delimiter, strict=True)
    try:
        header = [x.strip() for x in next(reader)]
        require(all(header) and len(set(header)) == len(header), "表头有重名或空字段")
        keys = {k: str(v).strip() for k,v in selector.items()}
        needed={col,*keys}
        if key is not None:needed.add(key)
        if weight is not None:needed.add(weight)
        if window is not None:needed.add(clock)
        require(needed<=set(header), f"列名不符。可用列 {header}")
        hn = list(range(start + 1, start + reader.line_num + 1))
        prev = start + reader.line_num
        hits = []
        for row in reader:
            lo, hi = prev+1, start+reader.line_num
            prev = hi
            if not row:
                continue
            require(len(row) == len(header), f"第 {lo} 行列数与表头不一致")
            values = dict(zip(header, row))
            if all(values[k].strip() == v for k,v in keys.items()):
                if window is not None:
                    try:stamp=instant(values[clock])
                    except ValueError as exc:raise ValueError(f"第 {lo} 行 {clock}：{exc}") from exc
                    if not lo_time<=stamp<hi_time:continue
                hits.append((values[col].strip(),lo,hi,values[key].strip() if key is not None else None,
                             values[weight].strip() if weight is not None else None))
    except csv.Error as exc:
        raise ValueError(f"读取表格失败，物理行 {start+reader.line_num}。{exc}") from exc
    return hn,hits

def get_cell(lines, selector, col, delimiter):
    require(selector, "请指定筛选字段和取值")
    hn,hits=_rows(lines,selector,col,delimiter)
    require(len(hits) == 1, f"{selector} 匹配 {len(hits)} 行 {[(a,b) for _,a,b,_,_ in hits[:6]]}，请核对或补全筛选条件")
    value,lo,hi,_,_ = hits[0]
    require(value, f"第 {lo} 行 {col} 为空，不能当成零")
    keep = [i for i in hn + list(range(lo,hi+1)) if lines[i-1].strip()]
    return value, keep

def get_group(lines,selector,col,delimiter,op,key=None,weight=None,window=None):
    """Use all matching numeric observations. Never discard bad cells or break a tie."""
    require(op in ("min","max","mean","sum","wmean"),"统计方式应为 min、max、mean、sum 或 wmean")
    require((op=="wmean" and isinstance(weight,str) and weight.strip()) or
            (op!="wmean" and weight is None),"wmean 必须指定 weight 权重列，其他方法不能传 weight")
    hn,hits=_rows(lines,selector,col,delimiter,key,weight,window)
    require(hits,f"{selector} 匹配 0 行")
    values,ids,weights=[],set(),[]
    for raw,lo,hi,ident,w in hits:
        if key is not None:
            require(bool(ident) and ident not in ids,f"第 {lo} 行 {key} 为空或重复，请查明粒度或补充筛选条件")
            ids.add(ident)
        try:values.append(decimal_token(raw))
        except (DecimalException,ValueError) as exc:
            raise ValueError(f"第 {lo} 行 {col} 缺值或非数值，未计算整组") from exc
        if weight is not None:
            try:v=decimal_token(w)
            except (DecimalException,ValueError) as exc:raise ValueError(f"第 {lo} 行权重无效") from exc
            require(v>0,f"第 {lo} 行的权重须大于零，未静默忽略")
            weights.append(v)
    with localcontext() as ctx:
        ctx.prec=60
        total=sum(values,Decimal(0))
        if weights:
            numerator=sum((x*w for x,w in zip(values,weights)),Decimal(0))
            denominator=sum(weights,Decimal(0))
            result=numerator/denominator
        else:
            result={"min":min(values),"max":max(values),"mean":total/len(hits),"sum":total}[op]
    extreme=op in ("min","max")
    cited=hn[:]
    winners=[]
    for (_,lo,hi,ident,_),v in zip(hits,values):
        if extreme and v!=result:continue
        if extreme:winners.append(ident if key is not None else f"L{lo}")
        cited.extend(i for i in range(lo,hi+1) if lines[i-1].strip())
    # The fingerprint includes non-winning members, even where their lines need not be quoted.
    members=hits if weights else [h[:4] for h in hits]
    scope=hashlib.sha256(json.dumps(members,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    info=dict(op=op,key=key,count=len(hits),winners=winners,total=str(total),population=scope)
    if weights:info.update(weight=weight,weighted_sum=str(numerator),weight_sum=str(denominator))
    if window is not None:info["window"]=list(window)
    if key is not None:
        info["members_sha256"]=hashlib.sha256(json.dumps(sorted(ids),ensure_ascii=False).encode()).hexdigest()
    return str(result),cited,info

def select_runs(rows):
    """Canonical closed runs, in original order. Never reorder series for convenience."""
    runs=[]
    for n in rows:
        require(type(n)==int and n>0 and (not runs or n>runs[-1][1]),"请按原文升序给不重复的物理行号")
        if runs and runs[-1][1]+1==n:runs[-1][1]=n
        else:runs.append([n,n])
    require(bool(runs),"没有入选记录，不能默认填零")
    return runs

def series_stat(lines,runs,method,field=None,sep=","):
    """Check every selected row. Only display endpoints and extrema in the answer."""
    require(method in ("count","sum","mean","min","max","sd","lag1","median"),"不支持该统计量")
    require(isinstance(runs,list) and runs,"未找到选中的行")
    ns=[]
    for span in runs:
        require(len(span)==2 and all(type(i)==int for i in span) and 1<=span[0]<=span[1]<=len(lines)
                and (not ns or span[0]>ns[-1]+1),"行段必须有序、合并且在原件范围内")
        ns.extend(range(span[0],span[1]+1))
    heads=[];links={};values=[]
    if field is not None:
        require(sep in (",","\t",";","|"),"分隔符无效")
        heads,hits=_rows(lines,{},field,sep)
        keep=set(ns)
        for raw,lo,hi,_,_ in hits:
            if lo in keep:
                links[lo]=[j for j in range(lo,hi+1) if lines[j-1].strip()]
                values.append(raw)
        require(len(values)==len(ns),"需给数据记录第一物理行，不能含表头、续行或空白")
    else:
        values=[lines[i-1].strip() for i in ns]
    require(all(values),"选中项含空值，请先按依据处理缺失")
    count=len(values)
    marks={ns[0],ns[-1]}
    fingerprint=hashlib.sha256(json.dumps([ns,values],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    info=dict(count=count,population=fingerprint)
    if method=="count":
        result=Decimal(count)
    else:
        x=[decimal_token(v) for v in values]
        with localcontext() as ctx:
            ctx.prec=56
            total=sum(x,Decimal(0))
            avg=total/count
            if method=="sum":result=total
            elif method=="mean":result=avg
            elif method=="median":
                ordered=sorted(x)
                result=(ordered[(count-1)//2]+ordered[count//2])/2
            elif method in ("min","max"):
                result=min(x) if method=="min" else max(x)
                ids=[i for i,y in zip(ns,x) if y==result]
                info["extreme_runs"]=select_runs(ids)
                marks.update((ids[0],ids[-1]))
            else:
                require(count>=2,"该统计量至少需要两条记录")
                residuals=[y-avg for y in x]
                ss=sum(r*r for r in residuals)
                if method=="sd":result=(ss/(count-1)).sqrt()
                else:
                    require(ss>0,"常数序列的自相关未定义")
                    result=sum(a*b for a,b in zip(residuals,residuals[1:]))/ss
    anchors=list(dict.fromkeys(heads+[k for n in sorted(marks) for k in links.get(n,[n])]))
    return str(result),anchors,info

def observation(lines,part):
    if part.get("op"):
        return get_group(lines,part["selector"],part["column"],part["delimiter"],part["op"],part.get("key"),
                         part.get("weight"),part.get("window"))
    raw,ns=get_cell(lines,part["selector"],part["column"],part["delimiter"])
    return raw,ns,{}

_NUM = r"[-+]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
def decimal_token(s):
    s = s.strip().replace("−","-")
    require(len(s)<=64 and re.fullmatch(_NUM,s), f"{s!r} 不是独立的十进制数，请核对占位符、单位或小数点")
    d = Decimal(s)
    require(abs(d.adjusted()) <= 120 and abs(d.as_tuple().exponent) <= 160, "数值超出可核对范围")
    return d

def quote_number(quote, literal):
    literal = str(literal).strip().replace("−","-")
    decimal_token(literal)
    tokens = re.findall(r"(?<![A-Za-z0-9_.+-])("+_NUM+r")(?![0-9]|\.[0-9])", quote.replace("−","-"))
    require(tokens.count(literal)==1, f"原文中未唯一定位数字 {literal}，请缩小引文范围或按列取数")
    return literal

def compute(expr, raw, places=None):
    """Exact decimal constants, + - * / and parentheses only. Never evaluate Python source."""
    require(isinstance(expr,str) and 0<len(expr)<=300 and raw,"请提供算式和来源")
    require(places is None or (type(places) is int and 0<=places<=15), "places 应为 0 至 15 的整数")
    expr = expr.strip()
    try:
        tree = ast.parse(expr,mode="eval")
    except SyntaxError as exc:
        raise ValueError("算式语法错误") from exc
    require(len(list(ast.walk(tree)))<=100,"算式过长")
    seen = set()
    def visit(t):
        if isinstance(t,ast.Name):
            require(t.id in raw, f"算式缺少有来源的输入 {t.id}")
            seen.add(t.id)
            return decimal_token(raw[t.id])
        if isinstance(t,ast.Constant) and type(t.value) in (int,float):
            return decimal_token(ast.get_source_segment(expr,t))
        if isinstance(t,ast.UnaryOp) and isinstance(t.op,(ast.UAdd,ast.USub)):
            x = visit(t.operand)
            return -x if isinstance(t.op,ast.USub) else x
        if isinstance(t,ast.BinOp):
            x,y = visit(t.left),visit(t.right)
            if isinstance(t.op,ast.Add): return x+y
            if isinstance(t.op,ast.Sub): return x-y
            if isinstance(t.op,ast.Mult): return x*y
            if isinstance(t.op,ast.Div):
                require(y != 0,"分母为零")
                return x/y
        raise ValueError("算式只允许来源变量、数字常量、括号和加减乘除")
    try:
        with localcontext() as ctx:
            ctx.prec = 60
            d = visit(tree.body)
            require(seen == set(raw), f"有未使用的来源 {sorted(set(raw)-seen)}")
            require(abs(d.adjusted())<=120,"结果量级不适合写入 JSON 数字")
            if places is not None:
                d = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
            value = int(d) if d==d.to_integral_value() else float(d)
            require(math.isfinite(value) and Decimal(str(value))==d, "结果含未表示的小数位，请按题意设置 places")
            return value, format(d,"f")
    except DecimalException as exc:
        raise ValueError("十进制运算失败，请检查数值与舍入位数") from exc

def render(expr, parts, label, places, unit):
    raw = {k:v["raw"] for k,v in parts.items()}
    typed=any("quantity" in p for p in parts.values())
    result,printed = measured(expr,parts,unit,places) if typed else compute(expr,raw,places)
    def sub(m):
        x = raw[m[0]]
        return "("+x+")" if x.startswith(("-","−","+")) else x
    shown = re.sub(r"(?<![0-9.])\b[A-Za-z_]\w*\b",sub,expr)
    def field(k,r):
        if "series" in r:
            block=r["series"]
            desc={"count":"计数","sum":"和","mean":"均值","min":"最小值","max":"最大值",
                  "median":"中位数","sd":"样本标准差(n−1)","lag1":"一阶自相关(全样本中心与平方和)"}[block["method"]]
            return f"{k}={block.get('field') or '原数列'}{desc}，{r['count']} 条，首尾行 {block['runs'][0][0]} 至 {block['runs'][-1][1]}"
        value=f"{k}={r['column']}"
        if not r.get("op"):return value
        chosen="、".join(str(a)+"="+str(b) for a,b in r["selector"].items()) or "全表"
        op={"min":"最小值","max":"最大值","mean":"平均值","sum":"总和","wmean":"加权平均值"}[r["op"]]
        if r.get("window"):
            name,lo,hi=r["window"]
            chosen+=f"，{lo} ≤ {name} < {hi}"
        detail=f"{chosen}，{r['count']} 条记录"
        if r["winners"]:detail+="，"+(r["key"] or "行号")+" "+"、".join(r["winners"])
        if r["op"]=="mean":detail+=f"，{r['total']} / {r['count']}"
        if r["op"]=="wmean":detail+=f"，按 {r['weight']} 加权，乘积和 / 权重和 = {r['weighted_sum']} / {r['weight_sum']}"
        return value+op+"（"+detail+"）"
    fields = "，".join(field(k,r) for k,r in parts.items() if "column" in r or "series" in r)
    context = "，".join(filter(None,[label,fields]))
    if typed:
        bindings="，".join(f"{k}={p['raw']} {p['quantity']}" for k,p in parts.items())
        return result,((context+"。") if context else "")+bindings+f"。统一量纲后 {expr} ≈ {printed} {unit}"
    equation=f"{expr} = {printed}" if expr in raw else f"{expr} = {shown} = {printed}"
    return result, ((context+"，") if context else "") + f"{equation} {unit}".rstrip()

def recheck(trace, result, lines_by_path):
    """Re-read the selector, raw cell, arithmetic, claim and answer for one recorded derivation."""
    def get(pointer):
        node = result
        for key in pointer:
            node=node[key]
        return node
    claim=get(trace["claim_at"])
    parts = trace["parts"]
    for name,part in parts.items():
        lines = lines_by_path[part["path"]]
        if "series" in part:
            raw,ns,info=series_stat(lines,**part["series"])
            require(all(part.get(k)==v for k,v in info.items()),f"{name} 入选记录或顺序变化")
            fragments=[lines[i-1].strip() for i in ns]
        elif "column" in part:
            raw,ns,info=observation(lines,part)
            require(all(part.get(k)==v for k,v in info.items()),f"{name} 统计范围或并列记录不一致")
            fragments = [lines[i-1].strip() for i in ns]
        else:
            ns = [part["line"]]
            fragments = [part["quote"]]
            raw = quote_number(fragments[0],part["raw"])
        require(raw==part["raw"],f"{name} 原始数值变动")
        if "unit_column" in part:
            u,loc=get_cell(lines,part["selector"],part["unit_column"],part["delimiter"])
            require(loc==ns and u==part.get("quantity"),f"{name} 单位列与数值行不一致")
        require(ns==part["lines"], f"{name} 行号变动")
        for n,q in zip(ns,fragments):
            require(1<=n<=len(lines) and q in lines[n-1] and
                    any(c.get("path")==part["path"] and c.get("line")==n and c.get("quote")==q and
                        c.get("sha256")==part["sha256"] and c.get("doc_id")==part["doc_id"]
                        for c in claim["citations"]), f"{name} 引文未绑定到原始表头或记录")
    value, text = render(trace["expr"],parts,trace["label"],trace["places"],trace["unit"])
    require(claim["text"]==text, "算式的文本与复算不一致")
    actual = get(trace["answer_at"])
    require(type(actual) in (int,float) and Decimal(str(actual))==Decimal(str(value)),
            f"复算结果 {value} 与答案 {actual} 不一致")
