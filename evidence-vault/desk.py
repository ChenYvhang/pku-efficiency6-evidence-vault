"""A short path from an evidence ledger to a verified delivery. No model calls."""
import sys,io,csv
from decimal import Decimal,localcontext,ROUND_HALF_UP
sys.dont_write_bytecode=True
from kb import KB,need
from calctrace import Derived
from replicate import Metric,Alignment,align_source
from fractions import Fraction

class Desk(KB):
    def __init__(self,ledger=None,*,statuses=None,**kwargs):
        super().__init__(**kwargs)
        self.result=self.plan(answers=[])
        self._places={}
        self._ids=set()
        self.C=None
        if ledger is not None:
            entries=self.table(ledger)
            need(entries and all({"id","sha256"}<=set(r) for r in entries),"台账需含 id,sha256 列，否则请手动 catalog")
            if statuses is None:
                for r in entries:
                    need(not(set(r)-{"id","sha256","version_status"}),"台账有其他字段，先确认状态并传入 statuses")
                statuses={r["id"]:r.get("version_status","current") for r in entries}
            self.C=self.catalog(entries,statuses)

    def path(self,ref):
        if ref not in self.registry:return self._in(ref)
        need(ref not in self.controls and ref not in self.files,"编号与路径相同，请按路径使用 KB")
        paths=self.registry[ref]["paths"]
        need(paths,f"{ref} 没有与摘要匹配的文件")
        return paths[0]

    def read(self,ref):
        """Decoded source units, never a preview."""
        return self.lines(self.path(ref))

    def sheets(self,ref):
        """Visible sheets containing static values, in workbook order."""
        return list(self._book(self.path(ref)).pages)

    def align(self,left,right,keys,fields=()):
        """Two reference ids or (id,sheet) pairs. Match exact text with multiplicity."""
        def data(x):
            ref,sheet=x if isinstance(x,tuple) else (x,None)
            path=self.path(ref)
            if self.encoding(path)=="xlsx":
                source=self._book(path)
                sheet,h,_,_=source.table(sheet)
                sep=None
            else:
                need(sheet is None and self.encoding(path) not in ("docx","pdf"),"使用分隔表或 (编号,工作表)")
                source=self.lines(path)
                h=next((n for n,t in enumerate(source,1) if t.strip() and not t.lstrip().startswith("#")),None)
                need(h is not None,"缺少表头")
                sep=self._delimiter(path,source[h-1])
            spec=dict(path=path,sha256=self._sha(path),header=h,sep=sep,sheet=sheet)
            return align_source(source,spec),spec
        a,u=data(left);b,w=data(right)
        x=Alignment(a,b,keys,fields)
        self._alignments.append(dict(sources=[u,w],summary=x.summary))
        return x

    def scan(self,ref,*,delimiter=None,header=None,sheet=None):
        """Yield (first physical line, string mapping). No materialized Record per row."""
        p=self.path(ref)
        if self.encoding(p)=="xlsx":
            need(delimiter is None,"工作簿不使用分隔符")
            for n,row in self._book(p).table(sheet,header)[3]:
                yield n,dict(row)
            return
        need(sheet is None and self.encoding(p) not in ("docx","pdf"),"工作表用 sheet 参数，正文用 v.read")
        lines=self.lines(p)
        head=next((n for n,t in enumerate(lines,1) if t.strip() and not t.lstrip().startswith("#")),None) if header is None else header
        need(type(head)==int and 1<=head<=len(lines),"缺少表头")
        sep=delimiter or self._delimiter(p,lines[head-1])
        need(sep in (",","\t",";","|"),"分隔符无效")
        rd=csv.reader(io.StringIO("\n".join(lines[head-1:])+"\n",newline=""),delimiter=sep,strict=True)
        try:
            keys=[s.strip() for s in next(rd)]
            need(keys and all(keys) and len(set(keys))==len(keys),"空白或重名表头")
            n=head+rd.line_num
            for cells in rd:
                start,n=n,head+rd.line_num
                if not cells:continue
                need(len(cells)==len(keys),f"{p} 第 {start} 行列数错误")
                yield start,dict(zip(keys,(v.strip() for v in cells)))
        except (StopIteration,csv.Error) as exc:raise ValueError(f"{p} 表格解析失败") from exc

    def stat(self,ref,ns,method,field=None,*,places=None,**options):
        """A source-checked statistic. A selected line is a physical row start, never a record number."""
        if ref in self.registry:options.setdefault("doc_id",ref)
        x=self.series(self.path(ref),ns,method,field,**options)
        return self.calc("x",x=x,places=places)

    @staticmethod
    def _delimiter(path,head):
        from vault import guess_delimiter
        return guess_delimiter(path,head)

    def n(self,ref,rows=None,*,by=None,sheet=None,where=None,first=False):
        """Row count, distinct nonempty key count, or earliest physical row."""
        need(by is None or (isinstance(by,(str,list,tuple)) and by),"by 须为非空列名或列名列表")
        need(type(first)==bool and not (first and by),"first 不与 by 合用")
        return self.m(ref,None,"first" if first else "groups" if by else "count",rows=rows,by=by,sheet=sheet,where=where)

    def match(self,left,right,keys,op="in",*,rows=None,other=None,fields=(),numeric=False):
        """Replay a two-table comparison, including both selected domains."""
        from replicate import relation_metric
        return relation_metric(self,left,right,keys,op,rows,other,fields,numeric)

    def m(self,ref,field,op="mean",*,rows=None,where=None,missing=(),by=None,minimum=1,
          weight=None,distinct=False,key=None,clock=None,step=None,bridge=False,header=None,delimiter=None,historical=False,sheet=None):
        """Return a bound aggregate. Combine with +, -, *, / and pass directly to add."""
        return Metric.leaf(self,ref,field,op,rows=rows,where=where,missing=missing,by=by,minimum=minimum,
                           weight=weight,distinct=distinct,key=key,clock=clock,step=step,bridge=bridge,
                           header=header,delimiter=delimiter,historical=historical,sheet=sheet)

    def _refs(self,sources):
        seen=set();found=[]
        for x in sources:
            if isinstance(x,tuple) and x and isinstance(x[0],str):
                doc,*ns=x
                path=self.path(doc)
                if self.encoding(path)=="xlsx":
                    need(ns and all(type(k)==str and "!" in k for k in ns),"Excel 引文请用 表名!A1")
                    items=[self.at(path,a,doc_id=doc if doc in self.registry else None) for a in ns]
                else:items=self.refs(doc,*ns)
            elif isinstance(x,list):items=self._refs(x)
            elif isinstance(x,dict) and "path" in x and "quote" in x:items=[x]
            else:raise ValueError("来源请传 (编号或路径,行号,...)、单个引文或引文列表")
            for c in items:
                key=(c["path"],c["line"],c["quote"],c.get("doc_id"))
                if key not in seen:seen.add(key);found.append(c)
        return found

    def add(self,qid,value,text,*sources,status="answered",missing=None,places=None):
        """Collect one supported answer. Extra question fields may be added to the returned dict."""
        key=str(qid)
        need(key and key not in self._ids,f"题号重复：{key}")
        need(isinstance(text,str) and text.strip(),f"{key} 需要论断")
        if status!="answered":
            need(value is None and str(missing or "").strip(),f"{key} 未决题需给 None 与 missing")
            if places is not None:
                need(type(places)==int and 0<=places<=15,"places 需要 0 至 15 的位数")
                places=None  # uniform formatting options never turn an unresolved value into a number
        refs=self._refs(sources)
        claims=[]
        bound=None
        if isinstance(value,Metric):
            need(value.owner is self and status=="answered","统计量不属于当前资料或题目未决")
            value,claim,bound=value.build(places)
            claims.append(claim)
            if not refs:refs=claim["citations"]
        if isinstance(value,Derived):
            claims.append(value.claim)
            if not refs:refs=value.claim["citations"]
            value=value.value
        need(refs,f"{key} 缺少证据；特殊无证据契约用 v.answer")
        claims.insert(0,self.claim(text,refs))
        if places is not None:
            need(type(places)==int and 0<=places<=15 and value is not None,"places 需要数值及 0 至 15 的位数")
            if isinstance(value,Fraction):
                from replicate import _round_ratio
                value=_round_ratio(value,places)[0]
            if not isinstance(value,Decimal) and type(value) not in (int,float):raise ValueError("places 仅支持数值")
            with localcontext() as ctx:
                ctx.prec=160
                x=Decimal(str(value))
                need(x.is_finite() and abs(x.adjusted())<=120,"数值非有限或超出范围")
                x=x.quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP)
                value=int(x) if x==x.to_integral_value() else float(x)
                need(Decimal(str(value))==x,"位数超出 JSON 可保真范围")
            self._places[key]=places
        need(not isinstance(value,(Decimal,Fraction)),"Decimal 或 Fraction 请指定 places")
        item=self.answer(qid,value,*claims,status=status,missing=missing)
        item.pop("rejected",None)
        self.result["answers"].append(item);self._ids.add(key)
        if bound is not None:
            bound.update(question=key)
            self._metric_entries[key]=bound
        return item

    def done(self,**kwargs):
        """Validate all named answers together, including the reference set, before writing."""
        result=self.result
        if result.get("status") is None:
            result["status"]="partial" if any(a["status"]!="answered" for a in result["answers"]) else "completed"
        if self._places:kwargs.setdefault("digits",self._places)
        return self.finish(result,**kwargs)

if __name__=="__main__":
    if sys.argv[1:2]==["--api"]:
        import inspect
        known=("__init__","read","scan","sheets","align","match","n","m","stat","add","done","path","refs","cite","at","rows","header","catalog","recover","search","write","measure","finish")
        requested=list(dict.fromkeys(s.rsplit(".",1)[-1] for s in sys.argv[2:])) or ["scan","m","align","add","done"]
        for name in requested:
            if name=="Desk":name="__init__"
            if name not in known:
                print("可查 "+" ".join(known))
                break
            fn=getattr(Desk,name)
            print(("Desk" if name=="__init__" else "v."+name)+str(inspect.signature(fn)).replace("(self, ","("))
            if name=="m":print("返回 Metric，支持四则。x.info['used'] 为行段，x.info['n'] 为计数，x.value 为 Decimal。")
            if name=="align":print("一对一行号对 matches、changed，单侧行号 left_only、right_only，同键多行组 ambiguous；same_bag 按键计重。")
            if name=="add":print("传 (编号或路径,行号或 Excel 地址,...)，返回 {id,status,value,claims,missing}。")
        sys.exit(0)
    from kb import main
    args=sys.argv[1:]
    if not any(k in args for k in ("--job","--task","--case","--full","--materials")):args=["--materials",*args]
    sys.exit(main(["init","--desk",*args]))
