"""Check weighted observations, absolute time windows and replay safety. No runtime network access."""
import json,sys,io,contextlib,tempfile,shutil,subprocess,zipfile
from pathlib import Path
sys.dont_write_bytecode=True
pkg=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(pkg))
from kb import KB,save,sha
from changes import compare
from calctrace import instant
checks=[]
def ok(label,state):
    assert state,label
    checks.append(label)
def refuse(label,f,fragment):
    try:f()
    except ValueError as exc:ok(label,fragment in str(exc))
    else:raise AssertionError(label)
def exercise(root):
    src,out,work=root/"input",root/"output",root/"work"
    (src/"lib").mkdir(parents=True)
    when=("at","2025-10-26T01:00:00+01:00","2025-10-26T01:00:00Z")
    body="""# sample
run,at,instrument,value,duration,remarks
a,2025-10-25T17:00:00-07:00,S,1.125,2,"from
archive"
b,2025-10-26T02:30:00+02:00,S,2.375,3,fresh
c,2025-10-26T01:00:00+00:00,S,10,1,right edge
d,2025-10-26T05:29:59.999999+05:30,S,11,4,early
e,2025-10-26T00:59:59.999999Z,S,2.375,5,late
f,not-a-time,X,12,,irrelevant
"""
    p="lib/raw.csv"
    (src/p).write_text(body,encoding="utf8")
    with zipfile.ZipFile(src/"lib/archive.zip","w") as z:
        z.writestr("one.csv",body.encode("utf-16"))
    save(src/"case.json",dict(case_id="t",material_root="lib",questions=[dict(id="Q",question="weighted")],
                               output_contract={"result.json":dict(case_id="t",status="",answers=[])}))
    v=KB(src,out,work)
    def group(v=v,p=p,window=when,op="wmean",weight="duration"):
        return v.group(p,{"instrument":"S"},"value",op,weight=weight,key="run",window=window)
    g=group()
    ok("weighted sum",g.source["weighted_sum"]=="21.250")
    ok("weighted mean",g.raw=="2.125" and g.weight_sum=="10" and g.count==3)
    ok("wrapped lines and end excluded",g.source["lines"]==[2,3,4,5,8])
    ok("explicit start and stop",g.source["window"]==list(when))
    ok("same instant",instant(when[1])==instant("2025-10-25T17:00:00-07:00"))
    ok("different offset in overlap",instant(when[1])!=instant(when[2]))
    ok("max ties",group(op="max",weight=None).winners==["b","e"])
    ok("archive",group(p="lib/archive.zip!/one.csv").raw==g.raw)
    ok("ordinary time-free aggregate",group(window=None,op="max",weight=None).raw=="11")
    refuse("omitted weight",lambda:group(weight=None),"指定")
    refuse("wrong weight column",lambda:group(weight="bad"),"列名")
    refuse("implicit equal weights",lambda:group(op="mean"),"权重")
    refuse("bad shape",lambda:group(window=when[:2]),"window")
    refuse("reversed window",lambda:group(window=("at",when[2],when[1])),"早于")
    for bad in ["2024-01-01","2024-01-01T19:00","2024-01-01T12:00:00-00:00","2024-01-01T12:00:00+03:60",
                "2025-02-29T12:00:00Z","2024-01-01 25:00Z","2024-01-01T18:15:60Z","2025-01-02T00:00:00.0000001Z"]:
        refuse("bad time "+bad,lambda:instant(bad),"")
    z=v.calc("g",g=g,places=2,unit="mm")
    ok("round only at end",z.value==2.13)
    R=dict(case_id="t",status="completed",answers=[v.answer("Q",z.value,z.claim)])
    with contextlib.redirect_stdout(io.StringIO()) as log:v.finish(R)
    ok("internal independent check","独立复核通过" in log.getvalue())
    pack=out/"_vault"
    run=lambda:subprocess.run([sys.executable,"-I","-X","utf8","-B",pack/"verify.py","--input",src],capture_output=True,encoding="utf8")
    ok("offline verification",run().returncode==0)
    for field,change in [("weight","value"),("weight_sum","7"),("weighted_sum","15"),("window",["at",when[1],"2025-10-26T00:59:50Z"])]:
        trace=pack/"citations.json";hashes=pack/"checksums.json"
        original=trace.read_bytes();old=hashes.read_bytes()
        o=json.loads(original)
        o["calculations"][0]["parts"]["g"][field]=change
        save(trace,o)
        updated=json.loads(old);updated["_vault/citations.json"]=sha(trace);save(hashes,updated)
        ok("changed "+field,run().returncode!=0)
        trace.write_bytes(original);hashes.write_bytes(old)
    new=root/"revised"
    shutil.copytree(src,new)
    def refresh(text):
        (new/p).write_text(text,encoding="utf8")
        return compare(KB,out,new,root/"change",recalculate=True)["recalculations"][0]
    results=refresh(body.replace("1.125,2","1.125,12"))
    ok("weight update",results["estimate"]==1.63)
    for bad in ("0","-2","","NaN","TBD"):
        ok("bad weight "+bad,refresh(body.replace("1.125,2","1.125,"+bad))["status"]=="blocked")
    ok("time correction",refresh(body.replace("2025-10-26T01:00:00+00:00","2025-10-26T00:01:00+00:00"))["observations"][0]["new_count"]==4)
    ok("ambiguous local time",refresh(body.replace("17:00:00-07:00","17:00:00"))["status"]=="blocked")
    ok("non-mutating",run().returncode==0)
    (src/"lib/list.tsv").write_text("id\tname\nS\t45\nSS\t999\n",encoding="utf8")
    (src/"lib/alias.csv").write_text("# list\n\nalias,target\nnight,star\nstar,z\n",encoding="utf8")
    (src/"lib/mixed.csv").write_text('a,b\nR,1\nR,2\nQ,"in\nside"\n',encoding="utf8")
    (src/"lib/note.txt").write_text("合格上限 1.05 arcsec\n附记 = {DOI 待补，原稿 2020}\n",encoding="utf8")
    k=KB(src,root/"m-out",root/"m-work")
    ok("unique single letter tab key",k.cite("lib/list.tsv","S\t")["quote"]=="S\t45")
    ok("unique CSV key",k.cite("lib/alias.csv","night,")["quote"]=="night,star")
    ok("header moves over blank and comment",k.header("lib/alias.csv")[0]["line"]==3)
    ok("reject by line",k.reject("lib/note.txt",reason="pending",line=1)["quote"]=="合格上限 1.05 arcsec")
    ok("reject with the adjacent value",k.reject("lib/note.txt","合格上限","pending")["quote"]=="合格上限 1.05 arcsec")
    ok("do not quote unrelated numbers",k.reject("lib/note.txt","DOI 待补","missing")["quote"]=="DOI 待补")
    refuse("ambiguous key",lambda:k.cite("lib/mixed.csv","R,"),"唯一")
    refuse("missing key",lambda:k.cite("lib/list.tsv","X\t"),"唯一")
    refuse("multiline key",lambda:k.cite("lib/mixed.csv","Q,"),"跨行")
    refuse("empty header line must not silently move",lambda:k.cite("lib/alias.csv",line=2),"太短")
    ok("choose row explicitly",k.cite("lib/mixed.csv","R,",line=3)["quote"]=="R,2")
    ok("duplicate selector stays rejected",len(k.cell("lib/mixed.csv",{"a":"Q"},"b").citations)==3)
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:exercise(Path(d))
    print(len(checks),"checks passed")
