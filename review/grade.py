"""Joint evidence and factual accuracy, no dependency on an installed Skill."""
import json,sys
from pathlib import Path
from decimal import Decimal as D
def read(path):return json.loads(Path(path).read_bytes())
def grade(folder,out):
    gold=read(Path(folder)/"gold.json")
    try:data=read(Path(out)/"result.json")
    except (OSError,ValueError):data={}
    if not isinstance(data,dict):data={}
    rows=data.get("answers")
    if type(rows)!=list:rows=[]
    docs=gold["docs"]
    def match(c):
        if type(c)!=dict or "doc_id" not in c:return
        p=c.get("path")
        if type(p)!=str or p not in docs:return
        m=docs[p]
        if not p.startswith("rules/") and m["id"] is None:return
        if m["id"]!=c["doc_id"] or c.get("sha256")!=m["sha"]:return
        n=c.get("cell") if p.endswith(".xlsx") else c.get("line")
        if not isinstance(n,(str,int)) or isinstance(n,bool):return
        n=str(n)
        q=c.get("quote")
        if q is None or not str(q).strip() or n not in m["text"]:return
        if p.endswith(".xlsx"):
            target=m["text"][n]
            if str(q)!=target:
                from decimal import InvalidOperation
                try:
                    if not D(str(q)).is_finite() or abs(D(str(q))-D(target))>D("1e-10"):return
                except (InvalidOperation,ValueError):return
        elif not isinstance(q,str) or q not in m["text"][n]:return
        return p,n
    def same(a,b):
        return (type(a) in (float,int) and type(b) in (float,int) and D(str(a))==D(str(b))) or type(a)==type(b) and a==b
    items=[]
    for q in gold["items"]:
        key=q["id"]
        hits=[a for a in rows if isinstance(a,dict) and a.get("id")==key]
        a=hits[0] if len(hits)==1 else {}
        factual=a.get("status")==q["status"] and "value" in a and same(a["value"],q["value"])
        claims=a.get("claims")
        valid=type(claims)==list and bool(claims)
        coords=set();bad=refs=0
        for cl in claims if valid else []:
            if not isinstance(cl,dict) or not isinstance(cl.get("text"),str) or not cl['text'].strip():
                valid=False;continue
            cites=cl.get("citations")
            if not isinstance(cites,list) or not cites:valid=False;continue
            for c in cites:
                refs+=1
                loc=match(c)
                if loc:coords.add(loc)
                else:bad+=1
        absent=[k for k in q["anchors"] if tuple(k) not in coords]
        gap=q['status']=="answered" or (type(a.get("missing"))==str and bool(a["missing"].strip()))
        grounded=valid and not bad and not absent and gap
        items.append(dict(id=key,ok=factual and grounded,factual=factual,evidence=grounded,
                          refs=refs,bad=bad,absent=absent,claims=valid,gap=gap))
    correct=sum(x["ok"] for x in items)
    shape=(data.get("case_id")==gold["case_id"] and data.get("status")=="partial" and len(rows)==len(items)
           and all(sum(isinstance(a,dict) and a.get("id")==x["id"] for a in rows)==1 for x in items))
    return dict(n=len(items),correct=correct,factual=sum(x["factual"] for x in items),evidence=sum(x['evidence'] for x in items),
                shape=shape,complete=shape and correct==len(items),issues=[x for x in items if not x['ok']],
                refs=sum(x['refs'] for x in items),bad=sum(x['bad'] for x in items))
if __name__=="__main__":print(json.dumps(grade(*sys.argv[1:]),ensure_ascii=False))
