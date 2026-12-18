"""Offline test cases. Each check exercises the public Desk API or a separate verifier process."""
import sys,tempfile,contextlib,json,io,subprocess,hashlib,random,statistics,zipfile
from pathlib import Path
from fractions import Fraction as F
from decimal import Decimal as D,localcontext,ROUND_HALF_UP
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode=True
from desk import Desk
from kb import save,sha
from changes import compare
passed=[]
def ok(name,b):
    assert b,name
    passed.append(name)
def refuse(name,fn):
    try:fn()
    except ValueError:passed.append(name)
    else:raise AssertionError(name)
def exercise(root):
    src=root/"input";out=root/"output";work=root/"work"
    (src/"data").mkdir(parents=True)
    main="data/a.csv"
    text=('# sheet\r\ndate;group;x;weight;note\r\n2020-02-27;甲;1;1;"a\r\nb"\r\n'
          '2020-02-28;甲;2;2;\r\n2020-02-29;甲;NA;1;\r\n2020-03-01;甲;4;1;\r\n2020-03-02;乙;5;1;\r\n')
    (src/main).write_bytes(text.encode("utf-8-sig"))
    dup="data/y.zip!/y.tsv"
    with zipfile.ZipFile(src/"data/y.zip","w") as z:
        z.writestr("y.tsv","day\tv\tt\ttick\n1\t42.5\t1\t2026-10-25T01:00:00+02:00\n2\t0\t1\t2026-10-25T01:00:00+01:00\n2\t0\t1\t2026-10-25T01:00:00+01:00\n3\t-0.15\t0\t2026-10-25T02:00:00+01:00\n")
    (src/"data/z.csv").write_text("id,val\nr,-1.225\ns,1.225\n",encoding="utf8")
    (src/"data/null.csv").write_text("id,val\nr,\ns,\n",encoding="utf8")
    (src/"data/ignored.csv").write_text("x\nprivate\n",encoding="utf8")
    (src/"rules.txt").write_text("methods: inspect all original records",encoding="utf8")
    save(src/"case.json",dict(case_id="check",material_root="data",restricted_paths=["data/ignored.csv"],admin_files=["rules.txt"],
       questions=[dict(id=q,question="test") for q in "1234567"],output_contract={"result.json":{"case_id":"","status":"","answers":[]}}))
    v=Desk(src=src,work=work,out=out)
    def m(op,**opts):return v.m(main,"x",op,missing="NA",**opts)
    ok("same delimiter",list(v.scan(main))[1][0]==5)
    ok("semicolon header",v.header(main)[0]["line"]==2)
    ok("semicolon table",v.table(main)[0]["group"]=="甲" and v.rows(main)[-1]["x"]=="5")
    ok("semicolon unique cell",v.cell(main,{"group":"乙"},"x").raw=="5")
    ok("semicolon group",v.group(main,{"group":"乙"},"x","max").raw=="5")
    ok("semicolon unique row",v.row(main,{"group":"乙"})[1]["line"]==8)
    ok("semicolon series",v.series(main,[3,5],"mean","x").raw=="1.5")
    ok("semicolon quoted header",v._delimiter("a.csv",'"station, code";"raw";"notes"')==";")
    ok("comma precedence",v._delimiter("a.csv",'"station; code","raw"')==",")
    ok("TSV remains TSV",v._delimiter("a.tsv","id\tx")=="\t")
    a=m("lag1",clock="date",step=1)
    b=m("lag1",clock="date",step=1,bridge=True)
    ok("calendar break",a.value==D(".4") and b.value==D(".3"))
    ok("explicit alternate",a.info["alternative"]=="0.3" and b.info["alternative"]=="0.4")
    ok("row starts",a.info["first_break"]==[5,7] and a.info["missing"]==[[6,6]])
    ok("record sequence skips wrapped continuation",m("pairs").value==2)
    ok("physical subset",m("mean",rows=[3,5,7]).info["used"]==[[3,3],[5,5],[7,7]])
    ok("calendar pairs",m("pairs",clock="date",step=1).value==2)
    ok("multiselection",m("count",where={"group":["甲","乙"]}).value==4)
    ok("count ignores missing",m("count").value==4 and v.m(main,None,"count").value==5)
    ok("mean",m("mean").value==3)
    ok("min",m("min").value==1 and m("min").info["ties"]==[3])
    ok("max",m("max").value==5 and m("max").info["ties"]==[8])
    ok("median",m("median").value==3)
    ok("sample sd",abs(m("sd").value**2-D(10)/3)<D("1e-24"))
    ok("unique",v.m(main,"group","unique").value==2)
    ok("strict head",v.m(main,'x','count',header=2).value==5)
    ok("no rows count",m("count",where={"x":9}).value==0)
    g=m("mean",by="group")
    ok("equal groups",abs(g.value-D(11)/3)<D("1e-24"))
    ok("threshold plus one",g.info["stricter_groups"]==1)
    ok("group count",m("groups",by=["group"],minimum=2).value==1)
    ok("pooled",m("pooled",by="group").value==3)
    ok("threshold",m("mean",by="group",minimum=3).info["below"]==[[8,8]])
    ok("weight",m("wmean",weight="weight").value==D("2.8"))
    ok("ratio",(100*m("sum")/m("count")).value==300)
    ok("reverse div",(1/m("count")).value==D("0.25"))
    ok("subtract",(1-a).value==D(".6"))
    ok("constant arithmetic",(-a*2+F(4,5)).value==0)
    ok("single value",v.m(main,"x","value",where={"group":"乙"}).value==5)
    ok("positive half up",f'{v.m("data/z.csv","val","max"):.2f}'=="1.23")
    ok("negative half up",f'{v.m("data/z.csv","val","min"):.2f}'=="-1.23")
    ok("empty marker",v.m("data/null.csv","val","count",missing="").value==0)
    du=v.m(dup,"v","count",distinct=True)
    ok("do not dedup implicitly",du.value==3 and v.m(dup,"v","count").value==4)
    ok("dedup trail",du.info["duplicates"]==[[4,4]])
    ok("DST offset",v.m(dup,"v","pairs",clock="tick",step=3600,distinct=True).value==2)
    ok("custom row key",v.m(dup,"v","count",key=["day"],distinct=True).value==3)
    for title,f in [
        ("auth",lambda:v.m("data/ignored.csv","x")),
        ("no guessed missing",lambda:v.m(main,"x")),
        ("no guessed empty",lambda:v.m("data/null.csv","val")),
        ("no missing group",lambda:m("mean",by="note")),
        ("min only by",lambda:m("count",minimum=2)),
        ("bad parameter",lambda:m("groups")),
        ("unknown operator",lambda:m("product")),
        ("wrong column",lambda:v.m(main,"unlisted")),
        ("ambiguous scalar",lambda:m("value")),
        ("key collision",lambda:v.m(dup,"v","count",key="day")),
        ("repeated time",lambda:v.m(dup,"v","lag1",clock="tick",step=3600)),
        ("zero weight",lambda:v.m(dup,"v","wmean",weight="t")),
        ("clock no step",lambda:m("lag1",clock="date")),
        ("non-time",lambda:m("mean",clock="date",step=1)),
        ("bad step",lambda:m("lag1",clock="date",step=0)),
        ("empty span",lambda:m("count",rows=[])),
        ("wrong span",lambda:m("count",rows=[4])),
        ("out of order",lambda:m("count",rows=[5,3])),
        ("no pairs",lambda:m("lag1",clock="date",step=10)),
        ("empty selection",lambda:m("mean",where={"group":"C"})),
        ("no threshold default",lambda:m("mean",by="group",minimum=11)),
        ("zero divisor",lambda:(a/(b-b)).build(2))]:
        refuse(title,f)
    # A concrete delivery, then change the sample after rehashing individual artifacts.
    for key,x in zip("12345",[a,b,a-b,g,du]):
        v.add(key,x,"measurement",("rules.txt",1),places=5)
    v.add("6",F(-245,200),"rational",("data/z.csv",2),places=2)
    v.add("7",None,"gap",("rules.txt",1),status="insufficient",missing="need additional reading")
    v.result["answers"][0]["value"]=3
    refuse("wrong before writing",lambda:v.done())
    v.result["answers"][0]["value"]=.4
    with contextlib.redirect_stdout(io.StringIO()):v.done()
    pack=out/"_vault"
    proof=json.loads((pack/"citations.json").read_bytes())
    ok("true coverage",proof["coverage"]==dict(numeric=6,bound=5,unbound=["6"]))
    ok("ratio kept",json.loads((out/"result.json").read_bytes())["answers"][5]["value"]==-1.23)
    ok("no leak","private" not in (pack/"review.html").read_text(encoding="utf8"))
    ok("sensitivity evidence","stricter_groups" in (pack/"review.html").read_text(encoding="utf8"))
    def run():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",pack/"verify.py","--input",src],text=True,encoding="utf8",capture_output=True)
    ok("standalone",run().returncode==0)
    for k,edit in [
      ("_vault/citations.json",lambda x:x["calculations"][0]["parts"]["x1"]["metric"].update(bridge=True)),
      ("_vault/citations.json",lambda x:x["calculations"][0]["parts"]["x1"]["details"].update(n=100)),
      ("_vault/citations.json",lambda x:x["calculations"][2]["tree"].__setitem__(0,"+")),
      ("_vault/citations.json",lambda x:x["calculations"][3]["parts"]["x1"]["details"].update(stricter_groups=3)),
      ("_vault/citations.json",lambda x:x["calculations"].pop()),
      ("result.json",lambda x:x["answers"][0].update(value=.3)),
      ("result.json",lambda x:x["answers"][0]["claims"][1]["citations"].pop()),
      ("result.json",lambda x:x["answers"][0]["claims"][1].update(text="invented"))]:
        f=out/k;original=f.read_bytes();z=json.loads(original);edit(z);save(f,z)
        ledger=pack/"checksums.json";sums=ledger.read_bytes();changed=json.loads(sums);changed[k]=sha(f);save(ledger,changed)
        ok("changed "+k,run().returncode==1)
        f.write_bytes(original);ledger.write_bytes(sums)
    ok("restored byte-identical",run().returncode==0)

def random_cases(root):
    src=root/"input";src.mkdir(parents=True)
    rng=random.Random(726001)
    save(src/"case.json",dict(case_id="independent"))
    data={}
    for i in range(80):
        order=[];tick=0
        for j in range(rng.randrange(24,80)):
            tick+=rng.choice([1,1,1,2])
            order.append((tick,j%4,None if rng.random()<.1 else rng.randint(-800,1300),rng.randint(1,50)))
        file=f"{i}.csv";data[file]=order
        (src/file).write_bytes(("time,g,x,w\n"+"".join(f"{t},{g},{x if x is not None else 'NA'},{w}\n" for t,g,x,w in order)).encode())
    v=Desk(src=src,out=root/"o",work=root/"w")
    with localcontext() as ctx:
        ctx.prec=80
        for name,order in data.items():
            rows=[(t,g,D(x),D(w)) for t,g,x,w in order if x is not None]
            series={t:x for t,g,x,w in rows}
            groups=[[x for t,g,x,w in rows if g==j] for j in range(4)]
            center=statistics.mean(series.values())
            s=sum((x-center)**2 for x in series.values())
            true=sum((x-center)*(series[t-1]-center) for t,x in series.items() if t-1 in series)/s
            conf=[("mean",{},center),("sd",{},statistics.stdev(series.values())),("median",{},statistics.median(series.values())),
                  ("lag1",dict(clock="time",step=1),true),("mean",dict(by="g",minimum=3),statistics.mean(statistics.mean(g) for g in groups if len(g)>=3)),
                  ("wmean",dict(weight="w"),sum(x*w for _,_,x,w in rows)/sum(w for _,_,_,w in rows))]
            for method,keys,expected in conf:
                metric=v.m(name,"x",method,missing="NA",**keys)
                ok(name+method,abs(metric.value-expected)<D("1e-45"))
                ok(name+" round",D(str(metric.build(8)[0]))==expected.quantize(D("1e-8"),rounding=ROUND_HALF_UP))
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d))
        random_cases(Path(d)/"more")
    print(len(passed),"checks passed")
