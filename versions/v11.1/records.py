"""Tabular origins and explicit version resolution. Also used inside the offline rechecker."""
import csv,io,re
from pathlib import PurePosixPath
from collections import defaultdict
from datetime import date
from typing import NamedTuple

def _guard(test,msg):
    if not test:raise ValueError(msg)

def _column_index(name):
    n=0
    for c in name:n=26*n+ord(c)-64
    return n

def grids(positions):
    """Sheet -> row -> column -> one-based ordinal among visible static cells."""
    result={}
    for i,spot in enumerate(positions,1):
        name,sep,cell=spot.rpartition("!")
        m=re.fullmatch(r"([A-Z]{1,3})([1-9]\d*)",cell)
        _guard(name and sep and m,"无效工作表位置")
        row=result.setdefault(name,{}).setdefault(int(m[2]),{})
        _guard(m[1] not in row,"重复的工作表地址 "+spot)
        row[m[1]]=i
    return result

def extract(lines,spots,sheet,header,delimiter):
    """Return columns and (row number, values, header anchors, record anchors) without filling down."""
    def locate(candidates):
        if isinstance(header,(str,list,tuple)):
            names=[header] if isinstance(header,str) else list(header)
            _guard(names and all(isinstance(x,str) and x.strip() for x in names),"指定非空列名")
            hits=[i for i,row in candidates if set(names)<=set(row)]
            _guard(len(hits)==1,f"表头列名匹配 {len(hits)} 行，补充列名或指定实际行号")
            return hits[0]
        _guard(header is None or type(header)==int and header>=1,"header 应为正行号或列名列表")
        return header
    data=[]
    if spots is not None:
        tabs=grids(spots)
        if sheet is None and len(tabs)==1:sheet=next(iter(tabs))
        _guard(sheet in tabs,f"请给 sheet= 工作表名，可用 {list(tabs)[:15]}")
        grid=tabs[sheet]
        top=locate((n,[lines[i-1].strip() for i in row.values()]) for n,row in grid.items()) or min(grid)
        _guard(top in grid,"未找到指定可见表头")
        cells=grid[top]
        cols=sorted(cells,key=_column_index)
        fields=[lines[cells[x]-1].strip() for x in cols]
        _guard(all(fields) and len(set(fields))==len(fields),"表头为空或重复")
        headers=dict(zip(fields,([cells[x]] for x in cols)))
        for n in sorted(grid):
            if n<=top:continue
            row=grid[n]
            _guard(row.keys()<=cells.keys(),f"第 {n} 行超出表头，请核对 header 或表格范围")
            values={k:(lines[row[x]-1].strip() if x in row else "") for k,x in zip(fields,cols)}
            links={k:([row[x]] if x in row else []) for k,x in zip(fields,cols)}
            data.append((n,values,headers,links))
    else:
        _guard(sheet is None,"只有 xlsx 使用 sheet")
        _guard(delimiter in (",","\t",";","|"),"分隔符无效")
        def candidates():
            reader=csv.reader(io.StringIO("\n".join(lines)+"\n",newline=""),delimiter=delimiter,strict=True)
            n=1
            try:
                for cells in reader:
                    yield n,[s.strip() for s in cells]
                    n=reader.line_num+1
            except csv.Error as exc:raise ValueError("表头扫描时遇到不规范引号") from exc
        top=locate(candidates()) or next((i for i,s in enumerate(lines,1) if s.strip() and not s.lstrip().startswith("#")),None)
        _guard(top and top<=len(lines),"没有可读表头")
        rd=csv.reader(io.StringIO("\n".join(lines[top-1:])+"\n",newline=""),delimiter=delimiter,strict=True)
        def indices(start,end):
            return [i for i in range(start,end+1) if lines[i-1].strip()]
        try:
            fields=[x.strip() for x in next(rd)]
            _guard(fields and all(fields) and len(fields)==len(set(fields)),"表头为空或重复")
            first=top+rd.line_num
            headers=dict.fromkeys(fields,indices(top,first-1))
            for row in rd:
                n=first;first=top+rd.line_num
                if not row:continue
                _guard(len(row)==len(fields),f"第 {n} 行与表头列数不同")
                data.append((n,dict(zip(fields,(x.strip() for x in row))),headers,dict.fromkeys(fields,indices(n,first-1))))
        except (csv.Error,StopIteration) as e:raise ValueError("分隔表解析失败") from e
    return fields,data

def resolve_editions(fields,data,keys,revision,drop):
    _guard(keys and len(set(keys))==len(keys) and revision not in keys,"复合键须非空、不重复且不含版本列")
    _guard(isinstance(drop,dict) and set(keys+[revision]+list(drop))<=set(fields),f"核对列名 {fields}")
    groups=defaultdict(list)
    mode=None
    for n,row,*_ in data:
        k=tuple(row[f] for f in keys)
        _guard(all(k),f"第 {n} 行复合键有空值")
        order=row[revision]
        if re.fullmatch(r"\d{1,40}",order):kind="integer";rank=int(order)
        elif re.fullmatch(r"\d{4}-\d\d-\d\d",order):kind="date";rank=date.fromisoformat(order)
        else:raise ValueError(f"第 {n} 行版本须为整数或 YYYY-MM-DD")
        _guard(mode in (None,kind),"版本类型混杂")
        mode=kind
        groups[k].append((rank,n,row))
    answer=[]
    for key,records in groups.items():
        best=max(r for r,n,row in records)
        ties=[(n,row) for r,n,row in records if r==best]
        status="conflict" if len(ties)>1 else (
            "dropped" if drop and all(ties[0][1][k]==str(v) for k,v in drop.items()) else "kept")
        answer.append(dict(key=list(key),status=status,top=[n for n,row in ties],prior=[n for r,n,row in records if r<best]))
    return answer

class Edition(NamedTuple):
    kept:list
    dropped:list
    conflicts:list
    prior:list
    def __repr__(self):
        return " ".join(f"{k}={len(v)}" for k,v in self._asdict().items())

class Record(dict):
    """Values are ordinary strings. Source references always refer to the original row."""
    def __init__(self,table,entry):
        self._tab=table
        self.n,values,self._head,self._links=entry
        super().__init__(values)
        self._original=values
    def refs(self,*columns,headers=True):
        _guard(self==self._original,"行已修改，请从原始记录取证")
        keys=list(columns) or list(self)
        _guard(set(keys)<=self.keys(),f"核对列名 {list(self)}")
        t=self._tab
        numbers=[i for links in ([self._head,self._links] if headers else [self._links])
                 for k in keys for i in links[k]]
        _guard(any(self._links[k] for k in keys),"所选字段均无可见原值，请同时引用标识列")
        refs=[]
        for i in dict.fromkeys(numbers):
            c=t.v.cite(t.path,line=i,historical=t.historical,doc_id=t.doc_id)
            if t.spots is not None:c["cell"]=t.spots[i-1]
            refs.append(c)
        return refs
    def __repr__(self):
        return f"#{self.n} "+" | ".join(str(x)[:36] for x in self.values())[:120]

class Records(list):
    def __init__(self,v,path,sheet=None,header=None,delimiter=None,historical=False,doc_id=None):
        self.v,self.path,self.historical,self.doc_id=v,v._in(path),historical,doc_id
        lines=v.lines(self.path)
        kind=v.encoding(self.path)
        _guard(kind not in ("docx","pdf"),"rows 用于分隔表或 xlsx 工作表")
        self.spots=v._locations[(v._sha(self.path),PurePosixPath(self.path).suffix.casefold())] if kind=="xlsx" else None
        self.options=dict(sheet=sheet,header=list(header) if isinstance(header,(list,tuple)) else header,delimiter=delimiter or ("\t" if self.path.lower().endswith(".tsv") else ","))
        self.columns,self._data=extract(lines,self.spots,**self.options)
        super().__init__(Record(self,entry) for entry in self._data)
    def __repr__(self):
        return f"{len(self)} rows {self.columns!r} "+repr(self[:2])+(" …" if len(self)>2 else "")
    def one(self,where):
        _guard(where and set(where)<=set(self.columns),f"核对条件字段 {self.columns}")
        matches=[x for x in self if all(x[k]==str(v).strip() for k,v in where.items())]
        _guard(len(matches)==1,f"条件匹配 {len(matches)} 行，应唯一")
        return matches[0]
    def latest(self,keys,revision,drop=None):
        _guard(len(self)==len(self._data) and all(isinstance(row,Record) and row._tab is self and
              row.n==original[0] and row==original[1] for row,original in zip(self,self._data)),"选版前不要修改原表或排序")
        spec=dict(keys=[keys] if isinstance(keys,str) else list(keys),revision=revision,drop={} if drop is None else dict(drop))
        decisions=resolve_editions(self.columns,self._data,**spec)
        trace=dict(path=self.path,sha256=self.v._sha(self.path),options=self.options,spec=spec,decisions=decisions)
        if trace not in self.v._editions:self.v._editions.append(trace)
        by={r.n:r for r in self}
        result=Edition([],[],[],[])
        for d in decisions:
            leaders=[by[n] for n in d["top"]]
            if d["status"]=="conflict":result.conflicts.append(leaders)
            else:getattr(result,d["status"]).extend(leaders)
            result.prior.extend(by[n] for n in d["prior"])
        return result
