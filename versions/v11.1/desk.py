"""A short path from an evidence ledger to a verified delivery. No model calls."""
import sys,io,csv
from decimal import Decimal,localcontext,ROUND_HALF_UP
sys.dont_write_bytecode=True
from kb import KB,need
from calctrace import Derived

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
        sep=delimiter or ("\t" if p.casefold().endswith(".tsv") else ",")
        need(sep in (",","\t",";","|"),"分隔符无效")
        head=next((n for n,t in enumerate(lines,1) if t.strip() and not t.lstrip().startswith("#")),None) if header is None else header
        need(type(head)==int and 1<=head<=len(lines),"缺少表头")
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
        if isinstance(value,Derived):
            claims.append(value.claim)
            if not refs:refs=value.claim["citations"]
            value=value.value
        need(refs,f"{key} 缺少证据；特殊无证据契约用 v.answer")
        claims.insert(0,self.claim(text,refs))
        if places is not None:
            need(type(places)==int and 0<=places<=15 and value is not None,"places 需要数值及 0 至 15 的位数")
            if not isinstance(value,Decimal) and type(value) not in (int,float):raise ValueError("places 仅支持数值")
            with localcontext() as ctx:
                ctx.prec=160
                x=Decimal(str(value))
                need(x.is_finite() and abs(x.adjusted())<=120,"数值非有限或超出范围")
                x=x.quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP)
                value=int(x) if x==x.to_integral_value() else float(x)
                need(Decimal(str(value))==x,"位数超出 JSON 可保真范围")
            self._places[key]=places
        need(not isinstance(value,Decimal),"Decimal 请指定 places")
        item=self.answer(qid,value,*claims,status=status,missing=missing)
        item.pop("rejected",None)
        self.result["answers"].append(item);self._ids.add(key)
        return item

    def done(self,**kwargs):
        """Validate all named answers together, including the reference set, before writing."""
        result=self.result
        if result.get("status") is None:
            result["status"]="partial" if any(a["status"]!="answered" for a in result["answers"]) else "completed"
        if self._places:kwargs.setdefault("digits",self._places)
        return self.finish(result,**kwargs)

if __name__=="__main__":
    from kb import main
    sys.exit(main(["init",*sys.argv[1:]]))
