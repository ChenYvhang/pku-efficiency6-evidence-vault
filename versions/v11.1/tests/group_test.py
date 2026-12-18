"""Unit checks for grouped evidence, independent replay, and provisional change analysis."""
import sys,tempfile,json,shutil,subprocess,io,contextlib,zipfile,hashlib
from pathlib import Path
pkg=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(pkg))
from kb import KB,save,sha
from changes import compare
from briefing import queries,select
from calctrace import get_group
passed=[]
def ok(name,v):
    assert v,name
    passed.append(name)
def reject(name,f,word):
    try:f()
    except ValueError as e:ok(name,word in str(e))
    else:raise AssertionError(name)
def test(d):
    src,out,work=d/"in",d/"out",d/"w"
    (src/"d").mkdir(parents=True)
    table="d/g.csv"
    body='# comments\r\nID,站,状态,测量,预估,备注\r\na,东,有效,1.20,4,"A\r\n表"\r\nb,西,有效,10,3,x\r\nc,东,有效,2.1,8,x\r\nd,东,有效,2.10,9,y\r\ne,东,撤回,3,7,y\r\n'
    (src/table).write_bytes(body.encode("gbk"))
    (src/"d/base.txt").write_text("常数 5 mm",encoding="utf8")
    with zipfile.ZipFile(src/"d/z.zip","w") as z:z.writestr("表.tsv",body.replace(",","\t").encode("utf-16"))
    case=dict(case_id=8,material_root="d",questions=[dict(id=q,question=q) for q in ("peak","avg","derived","none")],
              output_contract={"result.json":dict(case_id="n",status="partial",answers=[])})
    save(src/"case.json",case)
    v=KB(src,out,work)
    from briefing import brief
    screen=brief(v,"Original directive",1,["kb","init"],True)
    ok("avoid printing an already-read contract","Original directive" not in screen and "output_contract" not in screen)
    ok("material view preserves header and location","2| ID,站" in screen and "6| c,东" in screen)
    sel={"站":"东","状态":"有效"}
    repeated=v.search("有效",limit=3)
    ok("compact view retains exact total",repeated.total==8 and len(repeated)==3 and "3 / 8" in str(repeated))
    ok("one digest preview per file",str(repeated).count("d/g.csv")==1 and len(repeated[0]["sha256"])==64)
    ok("JSON and list semantics",json.loads(json.dumps(repeated))==list(repeated) and not v.search("absent"))
    call=lambda mode:v.group(table,sel,"测量",mode,key="ID")
    maxr,meanr=call("max"),call("mean")
    ok("ties",maxr.winners==["c","d"] and maxr.count==3)
    ok("physical lines in max",maxr.source["lines"]==[2,6,7])
    ok("physical lines in mean",meanr.source["lines"]==[2,3,4,6,7])
    ok("unrounded mean",meanr.raw=="1.80")
    ok("min",call("min").winners==["a"])
    ok("sum",call("sum").raw=="5.40")
    ok("whole table",v.group(table,{},"测量","max").winners==["L5"])
    ok("zipped tsv",v.group("d/z.zip!/表.tsv",sel,"测量","mean").raw==meanr.raw)
    reject("missing key",lambda:v.group(table,sel,"测量","mean",key="bad"),"列名")
    reject("empty group",lambda:v.group(table,{"站":"无"},"测量","min"),"0 行")
    reject("invalid op",lambda:call("first"),"统计方式")
    reject("not numeric",lambda:v.group(table,sel,"备注","mean"),"非数值")
    reject("duplicate id",lambda:v.group(table,sel,"测量","max",key="站"),"重复")
    reject("truncated record",lambda:get_group(["k,v","a,1","b"],{},"v",",","sum"),"列数")
    ok("one-character category",89 in select(["code,route"]+["a,乙"]*88+["a,甲"]+["a,乙"]*40,queries({"questions":["检查甲组"]})))
    neg=v.answer("none",None,status="insufficient",missing="待复核")
    peak=v.calc("x",x=maxr,unit="mm")
    avg=v.calc("x",x=meanr,unit="mm",places=2)
    cross=v.calc("x+b",x=maxr,b=v.number(v.cite("d/base.txt",line=1),5),places=2,unit="mm")
    ok("derived result",cross.value==7.1)
    ok("all tied records in statement","c、d" in peak.claim["text"])
    ok("mean equation","5.40 / 3" in avg.claim["text"])
    R=dict(case_id=8,status="partial",answers=[v.answer(q,r.value,r.claim) for q,r in [("peak",peak),("avg",avg),("derived",cross)]]+[neg])
    with contextlib.redirect_stdout(io.StringIO()):v.finish(R)
    verify=lambda:subprocess.run([sys.executable,"-I","-X","utf8","-B",out/"_vault/verify.py","--input",src],capture_output=True,encoding="utf8")
    good=verify()
    ok("independent recheck "+good.stderr,good.returncode==0 and "recomputed 3" in good.stdout)
    orig={p:sha(p) for p in out.rglob("*") if p.is_file()}
    new=d/"new";shutil.copytree(src,new)
    def revision(content=None,enabled=True):
        if content is not None:(new/table).write_bytes(content.encode("gbk"))
        doc=compare(KB,out,new,d/"check",recalculate=enabled)
        return {r["question"]:r for r in doc["recalculations"]}
    ok("no file changed",not revision())
    ok("flag opt in",not revision(body.replace("1.20","1.80"),False))
    trial=revision()
    ok("change only mean",trial["avg"]["estimate"]==2 and not trial["peak"]["value_changed"])
    ok("nonwinning row changed",trial["peak"]["observations"][0]["population_changed"])
    trial=revision(body.replace("2.10","2.05"))
    ok("tie broken but same maximum",not trial["peak"]["value_changed"] and trial["peak"]["membership_changed"])
    ok("correct winner",trial["peak"]["observations"][0]["new_winners"]==["c"])
    trial=revision(body.replace("1.20","2.40"))
    ok("cross formula sensitivity",trial["peak"]["estimate"]==2.4 and trial["derived"]["estimate"]==7.4)
    trial=revision(body.replace("撤回","有效"))
    ok("previously excluded included",trial["avg"]["observations"][0]["new_count"]==4 and trial["peak"]["estimate"]==3)
    trial=revision(body.replace("a,东","u,东"))
    ok("replaced identity with same size",trial["avg"]["membership_changed"] and not trial["avg"]["value_changed"])
    ok("non-numeric row change",all(x["status"]=="blocked" for x in revision(body.replace("1.20","NA")).values()))
    ok("nonunique after update",all(x["status"]=="blocked" for x in revision(body.replace("a,东","c,东")).values()))
    trial=revision(body.replace("10,3,x","100,3,x"))
    ok("non-selected row",not trial["peak"]["value_changed"] and not trial["avg"]["value_changed"])
    (new/"d/base.txt").write_text("常数 7 mm",encoding="utf8")
    ok("no guessing a text operand",revision()["derived"]["status"]=="blocked")
    (new/table).rename(new/"d/moved.csv")
    ok("no guessing a missing file",all(x["status"]=="blocked" for x in revision().values()))
    (new/"d/moved.csv").rename(new/table)
    save(new/"case.json",dict(case,restricted_paths=["d/g.csv"]))
    trial=revision()
    ok("withdrawn authorization",all(x["status"]=="blocked" and "original" not in x for x in trial.values()))
    ok("withdrawn file omitted from web report",table not in (d/"check/changes.html").read_text(encoding="utf8"))
    ok("old output invariant",all(sha(p)==h for p,h in orig.items()))
    pack=out/"_vault"
    trace=json.loads((pack/"citations.json").read_text(encoding="utf8"))
    trace["calculations"][0]["parts"]["x"]["winners"]=["c"]
    save(pack/"citations.json",trace)
    sums=json.loads((pack/"checksums.json").read_text(encoding="utf8"))
    sums["_vault/citations.json"]=sha(pack/"citations.json")
    save(pack/"checksums.json",sums)
    r=verify()
    ok("cannot drop one winner by editing trace",r.returncode==1 and "统计范围" in r.stdout)
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:test(Path(d))
    print(len(passed),"checks passed")
