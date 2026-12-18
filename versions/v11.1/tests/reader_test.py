"""Offline regression for compact previews, cross-file checks and the reviewer's single-file view."""
import sys,tempfile,json,io,contextlib,subprocess,re,hashlib
from pathlib import Path
sys.dont_write_bytecode=True
pkg=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(pkg))
from kb import KB,save,sha
from briefing import select,queries
checks=[]
def ok(label,test):
    assert test,label
    checks.append(label)
def run(root):
    src,work,out=[root/x for x in ("i","w","o")]
    (src/"data"/"hold").mkdir(parents=True)
    (src/"data"/"hold"/"invisible.txt").write_text("OUT_OF_SCOPE_Z",encoding="utf8")
    p="data/notes.csv"
    rows=["# score export","station,channel,raw,final"]+[f"X{i},a,8,7" for i in range(370)]
    rows[92]="Y74,b,0,5"
    rows[351]="R007,b,4,9"
    rows[360]="NO_BODY_LEAK,f,8,9"
    (src/p).write_text("\n".join(rows),encoding="utf8")
    (src/"data/copy.csv").write_bytes((src/p).read_bytes())
    h=sha(src/p)
    case=dict(case_id="demo",material_root="data",restricted_paths=["data/hold"],questions=[
        dict(id="Q1",question="R007 final?"),dict(id="Q2",question="Y74 final?")],broken_links=[dict(link_id="A",sha256=h,restore_to="back/file.csv")],
        output_contract=dict(result_fields={"case_id":"id","status":"completed or partial","answers":[],"recovery":[]}))
    save(src/"case.json",case)
    chosen=select(rows,queries(case))
    ok("both late records",92 in chosen and 351 in chosen)
    ok("header",1 in chosen)
    ok("bounded",len(chosen)<=12)
    ok("deterministic",chosen==select(rows,queries(case)))
    def cli(*opts):
        return subprocess.run([sys.executable,"-B",str(pkg/"kb.py"),"init","--src",src,"--work",work,"--out",out,*opts],
             capture_output=True,text=True,encoding="utf8",check=True).stdout
    init=cli()
    ok("physical locations","352| R007" in init and "93| Y74" in init)
    ok("scope","OUT_OF_SCOPE_Z" not in init and "invisible.txt" not in init)
    ok("copies",init.count("R007,b,4,9")==1 and "data/copy.csv" in init and "data/notes.csv" in init)
    ok("selection disclosed","非全文" in init)
    ok("partial draft",json.loads((out/"result.json").read_text(encoding="utf8"))["status"]=="partial")
    ok("expanded view","X30,a,8,7" in cli("--full"))
    v=KB(src,out,work)
    C=v.catalog([dict(id="S",sha256=h)],{"S":"current"},aliases={"old":"S"})
    v.write("index.json",C.index)
    rec=v.recover(h,"back/file.csv")
    v.write("ops.jsonl",v.ops)
    answer=lambda i,n:dict(id=i,status="answered",value=int(rows[n-1][-1]),claims=[dict(text="</script><script>EVIL()</script>",citations=[v.cite(p,line=2),v.cite(p,line=n)])])
    R=dict(case_id="demo",status="completed",answers=[answer("Q1",352),answer("Q2",93)],recovery=[dict(link_id="A",status="recovered",source=rec["src"])])
    with contextlib.redirect_stdout(io.StringIO()):
        result=v.finish(R)
    ok("valid cross-file contract",not result["citation_warnings"])
    pack=out/"_vault"
    page=(pack/"review.html").read_text(encoding="utf8")
    ok("no hidden content","OUT_OF_SCOPE_Z" not in page and "invisible.txt" not in page)
    ok("no unrelated sentence","NO_BODY_LEAK" not in page)
    ok("escaped data","<script>EVIL()" not in page)
    model=json.loads(re.search('<script type="application/json" id="data">(.*?)</script>',page,re.S)[1])
    ok("roundtrip literal",model["items"][0]["claims"]==["</script><script>EVIL()</script>"])
    ok("both answers mapped",[q["refs"] for q in model["items"]]==[[0,1],[2,3]])
    ok("line and sha",model["references"][1]["line"]==352 and model["references"][1]["sha256"]==h)
    ok("summary and registry",model["registry"]["S"]["status"]=="current" and model["totals"][1]==1)
    ok("integrity",json.loads((pack/"checksums.json").read_text(encoding="utf8"))["_vault/review.html"]==sha(pack/"review.html"))
    ok("re-init preserves delivery",bool(cli()) and json.loads((out/"result.json").read_text(encoding="utf8"))==R)
    for k,val,term in [("sha256","f"*64,"摘要"),("version_status","superseded","版本状态"),("paths",[p],"副本"),("aliases",[],"别名")]:
        v.write("index.json",[dict(C.index[0],**{k:val})])
        ok("mismatch "+k,any(term in w for w in v._crosscheck(R)))
    v.write("index.json",C.index)
    v.write("ops.jsonl",[dict(rec,dst="wrong/file.csv")])
    ok("log destination",any("ops.jsonl" in w for w in v._crosscheck(R)))
    v.write("ops.jsonl",v.ops)
    for wrong,term in [([],"缺少"),([dict(link_id="A",status="not_recovered")],"状态"),([dict(link_id="A",source="wrong")],"来源")]:
        ok("recovery "+term,any(term in w for w in v._crosscheck(dict(R,recovery=wrong))))
    (pack/"review.html").write_text("altered",encoding="utf8")
    proc=subprocess.run([sys.executable,"-B",pack/"verify.py","--input",src],capture_output=True)
    ok("viewer changed",proc.returncode==1 and b"review.html" in proc.stdout)
    w=KB(src,root/"single",root/"single-work")
    C=w.catalog([dict(id="S",sha256=h)],{"S":"current"},aliases={"old":"S"})
    w.recover(h,"back/file.csv")
    with contextlib.redirect_stdout(io.StringIO()):
        final=w.finish(R,index=C.index,log="ops.jsonl")
    ok("single call creates the complete set",all((w.out/f).is_file() for f in
       ["result.json","index.json","ops.jsonl","back/file.csv","_vault/review.html"]))
    ok("single call index",json.loads((w.out/"index.json").read_text(encoding="utf8"))==C.index)
    ok("single call log",json.loads((w.out/"ops.jsonl").read_text(encoding="utf8"))=={k:rec[k] for k in ["src","dst","sha256"]})
    ok("single call consistency",not final["citation_warnings"])
    try:
        w.finish(R,index=[])
    except ValueError as exc:
        ok("double write guarded","重复" in str(exc))
    else:
        raise AssertionError("accepted duplicate index")
    plain=KB(src,root/"plain",root/"plain-work")
    try:
        plain.finish(R,index=[],log="../trace.jsonl")
    except ValueError:
        ok("bad log path fails before index write", not (plain.out/"index.json").exists())
    else:
        raise AssertionError("accepted out-of-scope log")
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp))
    print(len(checks),"checks passed")
