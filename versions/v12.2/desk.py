"""A short path from an evidence ledger to a verified delivery. No model calls."""
import sys,io,csv
from decimal import Decimal,localcontext,ROUND_HALF_UP
sys.dont_write_bytecode=True
from kb import KB,need
from calctrace import Derived
from replicate import Metric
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

    def scan(self,ref,*,delimiter=None,header=None):
        """Yield (first physical line, string mapping). No materialized Record per row."""
        p=self.path(ref)
        need(self.encoding(p) not in ("xlsx","docx","pdf"),"Office 表格用 v.rows，正文用 v.read")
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

    def m(self,ref,field,op="mean",*,rows=None,where=None,missing=(),by=None,minimum=1,
          weight=None,distinct=False,key=None,clock=None,step=None,bridge=False,header=None,delimiter=None,historical=False):
        """Return a bound aggregate. Combine with +, -, *, / and pass directly to add."""
        return Metric.leaf(self,ref,field,op,rows=rows,where=where,missing=missing,by=by,minimum=minimum,
                           weight=weight,distinct=distinct,key=key,clock=clock,step=step,bridge=bridge,
                           header=header,delimiter=delimiter,historical=historical)

    def _refs(self,sources):
        seen=set();found=[]
        for x in sources:
            if isinstance(x,tuple) and x and isinstance(x[0],str):
                doc,*ns=x
                items=self.refs(doc,*ns)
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
    if sys.argv[1:]==["--api"]:
        import inspect
        for name in ("__init__","read","scan","m","stat","add","done"):
            print(("Desk" if name=="__init__" else "v."+name)+str(inspect.signature(getattr(Desk,name))).replace("(self, ","("))
        print("m → Metric。行号从 1 起。rows=升序首物理行编号。x.info 给 n 和 used 闭区间，x.value 给 Decimal。")
        print("add → 含 id/status/value/claims/missing 的字典。每个来源写 (编号或路径,行号,...)。自动填哈希与原文。")
        print("常用操作 count 行数，unique 不同文本数，groups 合格组数，mean 组等权，pooled 合并均值。")
        print("结果列表 v.result['answers']。done 后即完成。其他接口使用 kb.py api 函数名。")
        sys.exit(0)
    from kb import main
    sys.exit(main(["init",*sys.argv[1:]]))
