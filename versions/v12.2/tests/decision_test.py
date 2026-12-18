"""Standalone resolver and ledger checks, with clean-process verification of evidence and trace."""
import contextlib, io, json, sys, subprocess, tempfile, shutil
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kb import KB,save,sha,decode
from decisions import decide
from metrology import measured
from changes import compare
tests=[]
def check(label,condition):
    if not condition:raise AssertionError(label)
    tests.append(label)
def block(label,f):
    try:f()
    except ValueError:tests.append(label)
    else:raise AssertionError(label)
def policy():
    a=dict(id="default",issued="2024-01-01",start="2024-01-01")
    b=dict(a,id="local",issued="2024-03-15",start="2024-02-29",end="2024-05-01",when={"site":"E"},rank=1)
    c=dict(b,id="ban",void="local",start="2024-03-01",issued="2024-03-18")
    d=dict(c,id="cancel",void="ban",issued="2024-04-01")
    def get(rows=(a,b,c,d),site="E",on="2024-03-01",known="2024-05-03",**kw):
        return decide(rows,dict(site=site),on=on,known=known,**kw)
    check("order independent",get((c,d,b,a))==get())
    check("rescinded",get().ids==["local"])
    check("cutoff before publication",get(known="2024-03-14").ids==["default"])
    check("same-day publication",get(known="2024-03-15").ids==["local"])
    check("not yet withdrawn",get(known="2024-03-17").ids==["local"])
    check("withdrawn",get(known="2024-03-18").ids==["default"])
    check("cross-site",get(site="W").ids==["default"])
    check("leap",get(on="2024-02-29").ids==["local"])
    check("expiry",get(on="2024-05-01").ids==["default"])
    check("pre-start",get(on="2024-02-28").ids==["default"])
    check("no early default",get(on="2023-12-31").status=="insufficient")
    gap=get((a,dict(b,missing="无原件")))
    check("no lower precedence fallback",gap.status=="insufficient" and gap.ids==["local"] and "无原件" in gap.missing)
    check("unapproved",get((a,dict(b,enabled=False))).ids==["default"])
    check("unobserved class not wildcard",get(site=None).ids==[] and get(site="").status=="insufficient")
    check("enumerated",get(site=None,domains=dict(site=["E"])).ids==["local"])
    check("unknown class immaterial",get(site="",known="2024-03-19").ids==["default"])
    check("different exceptions",get((a,b,dict(b,id="later",issued="2024-04-02"))).status=="conflict")
    check("withdrawal independent rank",get((a,b,dict(c,rank=0))).ids==["default"])
    check("unknown scope only affects lower ranks",get((a,b,dict(a,id="top",rank=99)),site="").ids==["top"])
    check("two withdrawals",get((a,b,c,d,dict(c,id="other"))).ids==["default"])
    check("void outside applicability",get((a,b,dict(c,when={"site":"W"}))).ids==["local"])
    check("indeterminate fields",get((a,dict(b,when={"station":"W","site":"E"})),site=None).missing.startswith("待确认 site/station"))
    for label,fn in [
        ("requires signed boolean",lambda:get((dict(a,enabled="N"),))),
        ("invalid date",lambda:get(on="2025-02-29")),
        ("naive short date",lambda:get(on="03/04/24")),
        ("ambiguous scope",lambda:get((a,dict(b,when={"site":""})))),
        ("unmapped field",lambda:get((dict(a,expiry="2024-01-01"),))),
        ("bad rank",lambda:get((a,dict(b,rank="6.5")))),
        ("duplicate rules",lambda:get((a,a))),
        ("unmatched target",lambda:get((a,c))),
        ("self cancellation",lambda:get((dict(a,void="default"),))),
        ("cycle",lambda:get((dict(a,void="local"),dict(b,void="default")))),
        ("incorrect domain",lambda:get(domains={"site":["W"]})),
        ("wildcard fact",lambda:get(site="*")),
        ("nonpositive interval",lambda:get((dict(a,end="2024-01-01"),))),
        ("branch cap",lambda:get((a,dict(b,when={str(i):"Y" for i in range(13)}))))]:
        block(label,fn)

def units():
    def calc(expr,target,places=None,**pairs):
        return measured(expr,{k:dict(raw=str(v),quantity=u) for k,(v,u) in pairs.items()},target,places)[0]
    for x,u,y,v in [(1,"W",1000,"mW"),(1,"MW",10**9,"mW"),(1,"μW",1,"µW"),(1,"µs",1,"us"),
                      (1,"min",60,"s"),(1,"m²",10000,"cm^2"),(1,"mL",1000,"mm3"),
                      (1,"m³",1000,"L"),(1,"kWh",3600000,"J"),(1,"mg/L",1,"g/m3"),
                      (1,"mmol/L",1,"mM"),(1,"M",1000,"mol/m³"),(1,"mW/cm²",10,"W/m^2"),
                      (1,"m/s",3600,"m/h"),(1,"kg m⁻² s⁻¹",1,"kg*m^-2*s^-1"),
                      (1,"kg*m/s^2",1,"N"),(1,"Pa",1,"N/m²"),(1,"mV",0.001,"V"),
                      (1,"mJ/mm2",1000,"J/m2"),(1,"arcmin",60000,"mas"),
                      (100,"%",1,"1"),(1,"%",10000,"ppm"),(1,"‰",0.1,"%"),
                      (32,"°F",0,"°C"),(-40,"℃",-40,"°F"),(0,"°C",273.15,"K"),(373.15,"K",100,"°C")]:
        check(u+" to "+v,calc("x",v,x=(x,u))==y)
    check("offset and ratio",calc("(a-b)*t/f","mJ",a=(0.5,"mW"),b=(100,"uW"),t=(10,"s"),f=(50,"%"))==8)
    check("volume",calc("m/rho","mL",m=(100,"g"),rho=(1000,"kg/m³"))==100)
    check("fraction",calc("x/y","%",2,x=(1,"mm"),y=(3,"cm"))==3.33)
    check("negative ties",calc("-x","m",2,x=(1005,"mm"))==-1.01)
    check("round only once",calc("x/3*3","m",2,x=(1005,"mm"))==1.01)
    check("zero",calc("x","m",x=(0,"nm"))==0)
    check("electrical power",calc("a*b","W",a=(1,"kV"),b=(2,"mA"))==2)
    for sym in ("unknown","mmHg","m/s/s","m/s*s","m//s","m^0","μ","",None,"°F/m"):
        block("unsupported "+str(sym),lambda:calc("x","m",x=(1,sym)))
    for expr,target,args in [("x+y","m",dict(x=(1,"m"),y=(3,"m²"))),("x","s",dict(x=(1,"m"))),
            ("x*x","K",dict(x=(35,"°C"))),("x","m",dict(x=("NaN","m"))),("x/3","m",dict(x=(1,"m"))),
            ("x/0","m",dict(x=(1,"m"))),("abs(x)","m",dict(x=(1,"m"))),("x","m",dict(x=(2,"m"),y=(3,"m")))]:
        block(expr+" -> "+target,lambda:calc(expr,target,**args))
    for raw in ["μW","µW","cm²","m³","°C","−1.2"]:
        word="id,x\n1,"+raw+"\n"
        check("UTF8 "+raw,decode(word.encode())[0]==word)
def exercise(root):
    src,out,work=root/"in",root/"out",root/"w"
    (src/"lab").mkdir(parents=True)
    p="lab/input.csv"
    body='# export\n\nid,val,unit,remark\nA,10,μW,"x\ny"\nB,,mW,missing\nC,0,W,zero\n'
    (src/p).write_bytes(body.encode())
    save(src/"case.json",dict(case_id="review",material_root="lab",questions=[dict(id=q,question="check") for q in ("1","2")],
                              output_contract={"result.json":dict(case_id="t",status="partial",answers=[])}))
    v=KB(src,out,work)
    from briefing import _case_text
    quiz=[dict(id=str(i),question=str(i)+" sample") for i in range(25)]
    check("compact identical suffix","同式展开" in _case_text({"questions":quiz}))
    quiz[-1]["question"]+=" exception"
    check("one exception prevents compression",json.loads(_case_text({"questions":quiz}))["questions"]==quiz)
    report=v.plan(answers=[dict(id="1",value=0,status="answered")],status="partial")
    block("missing question",lambda:v.finish(report))
    report["answers"].append(dict(id="1",status="insufficient",value=None,missing="evidence absent"))
    block("duplicate question",lambda:v.finish(report))
    report["answers"][-1].update(id="2",value=0)
    block("no default for absent",lambda:v.finish(report))
    report["answers"][-1].update(value=None,missing="")
    block("reason required",lambda:v.finish(report))
    check("no preliminary file",not (out/"result.json").exists())
    def item(k,col):return v.cell(p,{"id":k},col)
    check("multiline evidence",[r["line"] for r in v.row(p,{"id":"A"})]==[3,4,5])
    check("empty measurement still citable",[r["line"] for r in v.row(p,{"id":"B"})]==[3,6])
    block("no row",lambda:v.row(p,dict(id="D")))
    block("cross-row unit substitution",lambda:v.measure("x",unit="mW",x=(item("A","val"),item("C","unit"))))
    z=v.measure("x",x=(item("A","val"),item("A","unit")),unit="mW",places=4)
    check("live unit column",z.value==0.01)
    refs=v.row(p,{"id":"A"})
    check("compact probes",sha(src/p) not in repr(refs) and sha(src/p)[:8] in repr(refs))
    check("full JSON",json.loads(json.dumps(refs))==refs and all(r["sha256"]==sha(src/p) for r in refs))
    check("no fields hidden by dict copy",dict(refs[0])["quote"]=="id,val,unit,remark")
    rule=dict(id="generic",issued="2025-01-01",start="2025-01-01",refs=v.row(p,dict(id="A")))
    d=v.decide([rule,dict(rule,id="special",rank=1,when={"mode":"new"})],{"mode":None},
               on="2025-01-01",known="2025-01-01",context=v.row(p,dict(id="B")))
    a=v.answer("2",None,d.claim,status=d.status,missing=d.missing)
    a["rules"]=d.ids
    data=v.plan(status="partial",answers=[v.answer("1",z.value,z.claim),a])
    a["value"]=1
    block("do not fill unknown",lambda:v.finish(data))
    a["value"]=None
    with contextlib.redirect_stdout(io.StringIO()):v.finish(data)
    pack=out/"_vault"
    def verify():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",pack/"verify.py","--input",src],capture_output=True,encoding="utf8")
    p0=verify()
    check("external verifier "+p0.stderr,p0.returncode==0 and "replayed 1 scoped" in p0.stdout and "recomputed 1" in p0.stdout)
    for label,fn in [("quantity",lambda ev:ev["calculations"][0]["parts"]["x"].update(quantity="mW")),
                     ("unit column",lambda ev:ev["calculations"][0]["parts"]["x"].update(unit_column="val")),
                     ("known date",lambda ev:ev["decisions"][0]["spec"].update(known="2024-01-01")),
                     ("condition",lambda ev:ev["decisions"][0]["spec"]["facts"].update(mode="new"))]:
        path=pack/"citations.json"; sums=pack/"checksums.json"
        b=path.read_bytes();h=sums.read_bytes()
        itemdata=json.loads(b);fn(itemdata);save(path,itemdata)
        hashes=json.loads(h);hashes["_vault/citations.json"]=sha(path);save(sums,hashes)
        check("altered "+label,verify().returncode==1)
        path.write_bytes(b);sums.write_bytes(h)
    nxt=root/"alternate"
    shutil.copytree(src,nxt)
    def update(s):
        (nxt/p).write_bytes(body.replace("10,μW",s).encode())
        return compare(KB,out,nxt,root/"report",recalculate=True)["recalculations"][0]
    check("different same-unit value",update("20,μW")["estimate"]==0.02)
    check("changed unit requires review",update("20,mW")["status"]=="blocked")
    check("original intact",verify().returncode==0)
if __name__=="__main__":
    policy();units()
    with tempfile.TemporaryDirectory() as t:exercise(Path(t))
    print(len(tests),"checks passed")
