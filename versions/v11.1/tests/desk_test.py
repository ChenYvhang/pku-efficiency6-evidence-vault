"""Sample coverage, source locators, rescoring and tamper checks. Only locally generated examples."""
import csv,sys,io,contextlib,subprocess,json,zipfile,tempfile,hashlib,random
from pathlib import Path
from decimal import Decimal,localcontext
from fractions import Fraction as F
sys.dont_write_bytecode=True
home=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(home))
from desk import Desk
from kb import save,sha
from calctrace import series_stat,select_runs
checks=[]
def check(name,state):
    assert state,name
    checks.append(name)
def rejects(name,fn):
    try:fn()
    except ValueError:checks.append(name)
    else:raise AssertionError(name)
def sample():
    text=["# observations","id,y,unit","a,1.2,h","b,-1,h","d,3.4,s","f,3.4,s"]
    def result(op):return series_stat(text,[[3,6]],op,"y")
    for op,x in [("count",4),("sum",7),("mean",1.75),("median",2.3),("min",-1),("max",3.4)]:
        check("result "+op,Decimal(result(op)[0])==Decimal(str(x)))
    check("tied endpoints",result("max")[2]["extreme_runs"]==[[5,6]])
    check("line ranges",select_runs(range(3,52))==[[3,51]] and select_runs([1,3,4,10])==[[1,1],[3,4],[10,10]])
    check("constant sd",Decimal(series_stat(["2","2"],[[1,2]],"sd")[0])==0)
    for label,ns in [("decreasing",[4,2]),("duplicate",[2,2]),("bool",[True]),("zero",[0]),("empty",[])]:
        rejects(label,lambda:select_runs(ns))
    for label,fn in [
      ("NaN",lambda:series_stat(["NaN"],[[1,1]],"mean")),
      ("bad token",lambda:series_stat(["-"],[[1,1]],"max")),
      ("blank",lambda:series_stat([""],[[1,1]],"count")),
      ("blank field",lambda:series_stat(["key,x","1,"],[[2,2]],"count","x")),
      ("too short",lambda:series_stat(["9"],[[1,1]],"sd")),
      ("zero variance",lambda:series_stat(["5","5"],[[1,2]],"lag1")),
      ("missing field",lambda:series_stat(text,[[3,4]],"mean","miss")),
      ("outside",lambda:series_stat(text,[[1,8]],"mean","y")),
      ("adjacent fragments",lambda:series_stat(text,[[3,4],[5,6]],"mean","y")),
      ("repeated fragments",lambda:series_stat(text,[[3,4],[4,5]],"mean","y")),
      ("header",lambda:series_stat(text,[[2,3]],"mean","y")),
      ("unsupported",lambda:result("geometric"))]:rejects(label,fn)
    rng=random.Random(904118)
    with localcontext() as ctx:
        ctx.prec=70
        for case in range(80):
            values=[rng.randrange(-500,600)+10**12 for _ in range(25)]
            sample=sorted(rng.sample(range(25),15))
            a=[values[i] for i in sample];n=len(a)
            s=sum(a);ss=sum(x*x for x in a)
            var=F(n*ss-s*s,n*(n-1))
            rho=F(n*n*sum(x*y for x,y in zip(a,a[1:]))-n*s*(2*s-a[0]-a[-1])+(n-1)*s*s,n*(n*ss-s*s))
            original=list(map(str,values));runs=select_runs([i+1 for i in sample])
            for op,exact in [("sd",(Decimal(var.numerator)/var.denominator).sqrt()),
                             ("lag1",Decimal(rho.numerator)/rho.denominator)]:
                got,*_=series_stat(original,runs,op)
                check(f"independent {op} {case}",abs(Decimal(got)-exact)<Decimal("1e-40"))
def runtime(root):
    src=root/"input";(src/"docs").mkdir(parents=True)
    dat='id,x,notes\r\nA,3,"A\r\nB"\r\nB,8,Q\r\nC,9,Z\r\nD,4,V\r\n'.encode()
    data="数字\n-1\n4\n7\n2\n".encode("utf-16")
    with zipfile.ZipFile(src/"docs/set.zip","w") as z:
        z.writestr("data.csv",dat);z.writestr("num.txt",data)
    h=lambda b:hashlib.sha256(b).hexdigest()
    (src/"register.csv").write_text("id,sha256\nS,"+h(dat)+"\nT,"+h(data)+"\nF,"+"3"*64+"\n",encoding="utf8")
    (src/"method.txt").write_text("verified procedure\nonly given evidence",encoding="utf8")
    save(src/"case.json",dict(case_id="sample",admin_files=["method.txt","register.csv"],material_root="docs",
        questions=[dict(id=str(i),question="test") for i in range(4)],output_contract={"result.json":{"case_id":"","status":"","answers":[]}}))
    v=Desk("register.csv",src=src,work=root/"w",out=root/"o")
    check("catalog",v.path("S")=="docs/set.zip!/data.csv" and not v.registry["F"]["paths"])
    check("UTF-16",v.read("T")[0]=="数字")
    check("physical rows",[n for n,_ in v.scan("S")]==[2,4,5,6])
    rejects("missing registered original",lambda:v.path("F"))
    rejects("missing column",lambda:v.stat("S",[2,4],"mean","wrong"))
    rejects("continuation",lambda:v.stat("S",[3,4],"mean","x"))
    for q,op in [("0","mean"),("1","sd")]:
        val=v.stat("S",[2,4,5,6],op,"x",places=5)
        v.add(q,val,"valid rows",("method.txt",1),places=5)
    v.add("2",Decimal("-1.235"),"rounding",("T",1,2),("T",1),places=2)
    rejects("id reused",lambda:v.add("2",4,"test",("T",1)))
    rejects("no source",lambda:v.add("3",5,"bad"))
    rejects("do not invent",lambda:v.add("3",1,"missing",("T",1),status="insufficient",missing="n/a"))
    v.add("3",None,"gap",("method.txt",2),status="insufficient",missing="not available")
    with contextlib.redirect_stdout(io.StringIO()) as console:v.done()
    check("compact",len(console.getvalue().encode())<900)
    out=root/"o";proof=out/"_vault"
    report=json.loads((out/"result.json").read_bytes())
    check("auto status",report["status"]=="partial")
    check("dedupe",len(report["answers"][2]["claims"][0]["citations"])==2)
    check("half-up",report["answers"][2]["value"]==-1.24)
    check("padded",b"6.00000" in (out/"result.json").read_bytes())
    def run():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",str(proof/"verify.py"),"--input",str(src)],capture_output=True,encoding="utf8")
    check("2 replays","recomputed 2" in run().stdout)
    paths={"proof":proof/"citations.json","contract":out/"result.json"}
    for kind,alter in [
        ("proof",lambda ev:ev["calculations"][0]["parts"]["x"]["series"].update(runs=[[2,2],[5,6]])),
        ("proof",lambda ev:ev["calculations"][0]["parts"]["x"].update(population="00"*32)),
        ("contract",lambda ev:ev["answers"][0].update(value=5)),
        ("contract",lambda ev:ev["answers"][0]["claims"][1]["citations"].pop())]:
        p=paths[kind];b=p.read_bytes()
        checksums=proof/"checksums.json";original=checksums.read_bytes()
        changed=json.loads(b);alter(changed);save(p,changed)
        m=json.loads(original);m[p.relative_to(out).as_posix()]=sha(p);save(checksums,m)
        x=run()
        check("changed "+kind,x.returncode==1 and "calculation" in x.stdout)
        p.write_bytes(b);checksums.write_bytes(original)
    check("restored",run().returncode==0)
if __name__=="__main__":
    sample()
    with tempfile.TemporaryDirectory() as t:runtime(Path(t))
    print(len(checks),"checks passed")
