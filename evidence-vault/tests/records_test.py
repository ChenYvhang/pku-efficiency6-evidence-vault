"""Revision, location and retest invariants. Only synthetic, locally generated input."""
from pathlib import Path
import subprocess,tempfile,sys,io,contextlib,json,zipfile
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kb import KB,sha,save
from briefing import brief
from records import extract
passed=[]
def ok(label,value):
    if not value:raise AssertionError(label)
    passed.append(label)
def reject(label,fn):
    try:fn()
    except ValueError:passed.append(label)
    else:raise AssertionError(label)
def book():
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        z.writestr("xl/workbook.xml",'<workbook xmlns:r="urn:r"><sheets><sheet name="S" r:id="r1"/><sheet name="M!2" r:id="r2"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",'<Relationships><Relationship Id="r1" Target="worksheets/1.xml"/><Relationship Id="r2" Target="worksheets/2.xml"/></Relationships>')
        z.writestr("xl/worksheets/1.xml",'<worksheet><sheetData><row><c r="A1"><v>summary</v></c></row></sheetData></worksheet>')
        z.writestr("xl/worksheets/2.xml",'''<worksheet><cols><col min="3" max="3" hidden="1"/></cols><sheetData>
        <row><c r="A1"><v>Header</v></c></row>
        <row><c r="A3"><v>ID</v></c><c r="AA3"><v>value</v></c><c r="B3"><v>seq</v></c><c r="C3"><v>private</v></c></row>
        <row><c r="A4"><v>r</v></c><c r="AA4"><v>4</v></c><c r="B4"><v>4</v></c></row>
        <row hidden="1"><c r="A9"><v>private</v></c></row>
        <row><c r="A12"><v>r</v></c><c r="AA12"><f>AA4+1</f><v>111</v></c><c r="B12"><v>12</v></c></row>
        </sheetData></worksheet>''')
    return b.getvalue()
def check(root):
    src,out,work=root/"input",root/"output",root/"work"
    (src/"data").mkdir(parents=True)
    p="data/s.csv";q="data/book.xlsx"
    (src/q).write_bytes(book())
    (src/p).write_bytes('# desc\r\n\r\nsite,key,seq,state,note\r\nA,x,2,ok,"one\r\ntwo"\r\nA,x,10,void,updated\r\nB,x,1,ok,\r\nB,w,2,ok,2\r\nB,w,2,ok,1\r\n'.encode())
    save(src/"case.json",dict(case_id="revision",material_root="data",questions=[dict(id="X",question="recheck")],
                              output_contract={"result.json":{"case_id":"id","answers":[],"status":"partial"}}))
    v=KB(src,out,work)
    t=v.rows(p)
    ok("rows",[x.n for x in t]==[4,6,7,8,9])
    ok("wrapped cite",[c["line"] for c in t[0].refs()]==[3,4,5])
    ok("compact repr",len(str(t))<150 and len(t)==5)
    ok("uniqueness",t.one(dict(site="B",key="x")).n==7)
    reject("duplicate one",lambda:t.one(dict(site="A")))
    b=t.latest(["site","key"],"seq",drop=dict(state="void"))
    ok("no resurrection",[x.n for x in b.kept]==[7] and b.dropped==[t[1]] and b.prior==[t[0]])
    ok("ties retained",b.conflicts==[[t[3],t[4]]])
    reject("unknown keys",lambda:t.latest("name","seq"))
    reject("non-numeric",lambda:t.latest("key","state"))
    reject("empty key",lambda:t.latest("note","seq"))
    reject("empty table",lambda:extract([],None,None,None,","))
    reject("broken CSV",lambda:extract(["a,b","a"],None,None,None,","))
    reject("different keys",lambda:t[0].refs("u"))
    reject("bad header",lambda:v.rows(q,"M!2"))
    reject("pick sheet",lambda:v.rows(q))
    x=v.rows(q,"M!2",3)
    ok("Excel column order",x.columns==["ID","seq","value"])
    ok("hidden and formula ignored",x[1]["value"]=="" and x[1].n==12 and len(x)==2)
    ok("real addresses",[c["cell"] for c in x[0].refs("ID","value")]==["M!2!A3","M!2!AA3","M!2!A4","M!2!AA4"])
    reject("no formula evidence",lambda:x[1].refs("value"))
    ok("new empty record",x.latest("ID","seq").kept[0].n==12)
    ok("detect xlsx header",v.rows(q,"M!2",["ID","seq"]).latest("ID","seq").kept[0].n==12)
    ok("detect CSV header",v.rows(p,header=["seq","site"])[1].n==6)
    reject("ambiguous header",lambda:v.rows(p,header="A"))
    reject("no header",lambda:v.rows(q,"M!2",["unknown"]))
    reject("empty header",lambda:v.rows(p,header=[]))
    api=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve().parents[1]/"kb.py"),"api","rows","row.refs","finish","claim","latest","number"],cwd=root,capture_output=True,encoding="utf8")
    ok("API works without /input",api.returncode==0 and "digits=None" in api.stdout and "headers=True" in api.stdout and len(api.stdout.encode())<1200)
    c=x[0].refs("value",headers=False)[0]
    c.pop("line")
    ok("address enough",not v.check_citations([c])[1])
    ok("swapped address caught",v.check_citations([dict(c,line=6,cell="M!2!B4")])[1])
    view=brief(v,"task",1,["kb.py","init"])
    ok("sheet preview","M!2" in view and "AA=value" in view and "111" not in view.split("[xlsx")[-1].split("\n\n")[0] and "private" not in view)
    data=v.plan(status="partial",answers=[v.answer("X",None,v.claim("Record missing",x[1].refs(),t[1].refs()),status="insufficient",missing="incomplete")])
    with contextlib.redirect_stdout(io.StringIO()):v.finish(data)
    folder=out/"_vault"
    def verify():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",folder/"verify.py","--input",src],capture_output=True,encoding="utf8")
    proc=verify()
    ok("verify "+proc.stderr,proc.returncode==0 and "replayed 3 revision tables" in proc.stdout)
    ev=folder/"citations.json";sums=folder/"checksums.json"
    m=json.loads(ev.read_bytes());m["editions"][0]["decisions"][0]["status"]="kept";save(ev,m)
    sig=json.loads(sums.read_bytes());sig["_vault/citations.json"]=sha(ev);save(sums,sig)
    ok("detect altered selection",verify().returncode==1)
    t[0]["seq"]="900"
    reject("annotation cannot change decision",lambda:t.latest("site","seq"))
    reject("annotation cannot be cited",lambda:t[0].refs())
    (src/"data/dates.tsv").write_text("id\tdate\np\t2024-02-28\np\t2024-02-29\n",encoding="utf8")
    v2=KB(src,root/"o2",root/"w2")
    ok("calendar order",v2.rows("data/dates.tsv").latest("id","date").kept[0].n==3)
    rows=[v2.answer("X",1.25,v2.claim("long context "*520,v2.row(p,dict(site="B",key="x"))))]
    plan=v2.plan(answers=rows,status="completed")
    reject("no silent rounding",lambda:v2.finish(plan,digits={"X":1}))
    reject("unknown id",lambda:v2.finish(plan,digits={"Y":3}))
    reject("cannot pad missing answer",lambda:v2._padded(data,{"X":4}))
    with contextlib.redirect_stdout(io.StringIO()) as buf:v2.finish(plan,digits={"X":5})
    raw=(v2.out/"result.json").read_text(encoding="utf8")
    ok("numeric spelling before checksum",'"value": 1.25000' in raw and json.loads(raw)==plan)
    old=v2.out/"_vault"
    ok("compact report",(old/"qa_report.md").stat().st_size<1800 and "qa_details.md" in (old/"qa_report.md").read_text(encoding="utf8"))
    ok("details preserved","long context "*500 in (old/"qa_details.md").read_text(encoding="utf8"))
    ok("both accounted",{"_vault/qa_report.md","_vault/qa_details.md"}<=json.loads((old/"checksums.json").read_bytes()).keys())
    ok("alert visible","X=1.25" in buf.getvalue())
    ok("integer preserved",b'4.00' in v2._padded(dict(answers=[dict(id="1",value=4)]),{"1":2}))
    ok("collision safe",b'2.500' in v2._padded(dict(text="__decimal_slot_0__",answers=[dict(id="1",value=2.5)]),{"1":3}))
def verify_workbooks(root):
    from desk import Desk
    from vault import decode
    raw="Pınar Tüfekci and Gürgen".encode("utf8")
    ok("UTF8 name in English metadata",decode(raw)==(raw.decode(),"utf-8"))
    s=root/"in";s.mkdir()
    (s/"demo.xlsx").write_bytes(book())
    (s/"l.csv").write_bytes(b"site,id,q\nA,u,1\nA,u,2\nA,t,4\nB,t,6\nC,j,9\n")
    (s/"r.csv").write_bytes(b"id,q,site\nu,2,A\nu,1,A\nt,4,A\nt,8,B\nx,1,E\n")
    (s/"same.csv").write_bytes(b"site,id,q\nB,t,6\nA,t,4\nC,j,9\nA,u,2\nA,u,1\n")
    (s/"task.md").write_bytes(b"TASKMARK")
    save(s/"case.json",dict(case_id="CASEMARK",questions=[dict(id="q",question="recheck")],
        output_contract={"result.json":dict(case_id="id",status="x",answers=[])}))
    d=Desk(src=s,out=root/"out",work=root/"work")
    def preview(*opts):
        r=subprocess.run([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve().parents[1]/"desk.py"),*opts,
                          "--src",s,"--out",root/"cli","--work",root/"scratch"],capture_output=True,encoding="utf8")
        ok("cli exits "+r.stderr,r.returncode==0)
        return r.stdout
    for args,t,c in [((),False,False),(("--task",),True,False),(("--case",),False,True),(("--job",),True,True)]:
        output=preview(*args)
        ok("preview exactly requested parts",(output.count("TASKMARK"),output.count("CASEMARK"))==(int(t),int(c)) and "demo.xlsx" in output)
    ok("no redundant navigation", "直接写" in output and "done" in output)
    other=Desk(src=s,out=root/"other",work=root/"otherwork")
    loc=("l.csv",2)
    reject("unknown precision on gap",lambda:other.add("q",None,"text",loc,status="insufficient",missing="a",places=True))
    reject("no number on gap",lambda:other.add("q",0,"text",loc,status="insufficient",missing="a",places=3))
    reject("no silent gap",lambda:other.add("q",None,"text",loc,status="insufficient",places=3))
    reject("no formatting a null answer",lambda:other.add("q",None,"text",loc,places=3))
    gap=other.add("q",None,"text",loc,status="insufficient",missing="unknown",places=3)
    ok("uniform options preserve null",gap["value"] is None and not other._places and gap["missing"]=="unknown")
    with contextlib.redirect_stdout(io.StringIO()):other.done()
    ok("null round-trip", json.loads((other.out/"result.json").read_bytes())["answers"]==[gap])
    ok("sheets",d.sheets("demo.xlsx")==["S","M!2"])
    q=list(d.scan("demo.xlsx",sheet="M!2",header=3))
    ok("xlsx row IDs",q[0][0]==4 and q[1][0]==12 and q[1][1]["value"]=="")
    q[0][1]["seq"]="edited"
    x=d.m("demo.xlsx","seq","sumsq",sheet="M!2",header=3)
    ok("isolated read and sumsq",x.value==160 and x.info["addresses"]==["M!2!B3","M!2!B4","M!2!B12"])
    reject("wrong table",lambda:d.m("demo.xlsx","seq","count",sheet="bad"))
    reject("no silent empty",lambda:d.m("demo.xlsx","value","mean",sheet="M!2",header=3))
    reject("forbidden cell",lambda:d.at("demo.xlsx","M!2!C4"))
    reject("wrong selection",lambda:d.m("demo.xlsx","seq","count",sheet="M!2",header=3,rows=[9]))
    ok("worksheet subset",d.m("demo.xlsx","seq","mean",sheet="M!2",header=3,rows=[12]).value==12)
    ok("sheet address",d.at("demo.xlsx","M!2!B12")["cell"]=="M!2!B12")
    delta=d.align("l.csv","r.csv",["site","id"],["q"])
    ok("unique joined keys",delta.matches==[(4,4),(5,5)] and delta.changed==[(5,5)])
    ok("unique unmatched",delta.left_only==[6] and delta.right_only==[6])
    ok("honest multiple keys",delta.ambiguous==[([2,3],[2,3])])
    twins=d.align("l.csv","same.csv",["site","id","q"])
    ok("same with reorder",twins.same_bag and not twins.same_order and twins.shared_instances==5)
    reject("bad key",lambda:d.align("l.csv","r.csv","unknown"))
    z=d.m("l.csv","q","sum")
    d.add("q",x+z,"joined evidence",("demo.xlsx","M!2!A4"),("l.csv",1,4),("r.csv",1,4),("same.csv",1,2))
    with contextlib.redirect_stdout(io.StringIO()):d.done()
    pack=d.out/"_vault"
    def validate():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",pack/"verify.py","--input",s],capture_output=True,encoding="utf8")
    proc=validate()
    ok("mixed sources independent "+proc.stderr,proc.returncode==0 and "replayed 2 table comparisons" in proc.stdout and "recomputed 1" in proc.stdout)
    for name,fn in [("alignment count",lambda j:j["alignments"][0]["summary"].update(changed=77)),
                    ("worksheet switch",lambda j:j["calculations"][0]["parts"]["x1"]["metric"].update(sheet="S")),
                    ("wrong cell",lambda j:j["calculations"][0]["parts"]["x1"]["details"]["addresses"].pop())]:
        f=pack/"citations.json";sig=pack/"checksums.json";raw=f.read_bytes();original=sig.read_bytes()
        j=json.loads(raw);fn(j);save(f,j);idx=json.loads(original);idx["_vault/citations.json"]=sha(f);save(sig,idx)
        ok(name,validate().returncode==1)
        f.write_bytes(raw);sig.write_bytes(original)
    ok("restore",validate().returncode==0)

def relational(root):
    from desk import Desk
    from fractions import Fraction
    src=root/"sources";src.mkdir()
    save(src/"case.json",dict(case_id="multi",questions=[dict(id=str(i),question="check") for i in range(1,8)],
        output_contract={"result.json":dict(case_id="id",status="x",answers=[])}))
    (src/"a.csv").write_bytes(b"k,id,x\n01,A,10\n01,A,20\n02,A,30\n04,C,50\n05,D,80\n")
    (src/"b.csv").write_bytes(b"id,x,k\nA,10,1\nA,33,02\nA,33,02\nC,50,04\nE,90,09\n")
    (src/"demo.xlsx").write_bytes(book())
    a,b="a.csv","b.csv"
    v=Desk(src=src,out=root/"out",work=root/"work")
    key=["k","id"]
    m=v.match
    for case,want in [(v.n(a),5),(v.n(a,by=key),4),(v.n(a,where={"k":"01"}),2),
        (v.n(a,[4,5],first=True),4),(m(a,b,key),2),(m(a,b,key,"out"),3),(m(a,b,key,"first"),4),
        (m(a,b,"k","in",numeric=True),4),(m(b,a,key),3),(m(a,a,key,"same"),1),(m(a,b,key,"same"),0),
        (m(a,b,key,"changed",rows=[4,5,6],other=[3,5,6],fields="x"),1),
        (m(a,b,key,rows=[2,4],other=[5,6]),0),(v.m("demo.xlsx","seq","first",sheet="M!2",header=3),4)]:
        ok("relation "+repr(case),case.value==want)
    reject("refuse hidden ambiguity",lambda:m(a,b,key,"changed",fields="x"))
    reject("no numeric guess",lambda:m(a,b,key,numeric=True))
    reject("ambiguous first",lambda:v.n(a,by=key,first=True))
    reject("no first",lambda:m(a,b,key,"first",rows=[2]))
    reject("empty by",lambda:v.n(a,by=[]))
    reject("empty domain",lambda:m(a,b,key,other=[]))
    reject("bad end",lambda:m(a,b,key,other=[99]))
    reject("out of order",lambda:m(a,b,key,rows=[5,2]))
    reject("unknown key",lambda:m(a,b,"bad"))
    reject("bad match mode",lambda:m(a,b,key,"maybe"))
    reject("no duplicate field",lambda:m(a,b,["id","id"]))
    reject("fields without changes",lambda:m(a,b,key,fields="x"))
    items=[v.n(a,by=key),m(a,b,key),m(a,b,key,"out"),m(a,b,key,"first"),
           m(b,a,key)-m(a,b,key),m(a,b,"k",numeric=True)/v.n(a),v.m("demo.xlsx","seq","first",sheet="M!2",header=3)]
    for j,x in enumerate(items,1):v.add(str(j),x,"Comparison",places=2)
    with contextlib.redirect_stdout(io.StringIO()):v.done()
    folder=v.out/"_vault";ev=folder/"citations.json";sig=folder/"checksums.json"
    raw=ev.read_bytes();checks=sig.read_bytes()
    def verify():
        return subprocess.run([sys.executable,"-I","-B","-X","utf8",folder/"verify.py","--input",src],capture_output=True,encoding="utf8")
    report=verify()
    ok("seven bound and replayed "+report.stdout[-300:],report.returncode==0 and json.loads(raw)["coverage"]==dict(numeric=7,bound=7,unbound=[]))
    for label,edit in [
      ("right table reselected",lambda p:p["tables"][1].update(runs=[[2,3]])),
      ("right table digest",lambda p:p["tables"][1].update(sha256="0"*64)),
      ("key changed",lambda p:p["metric"].update(keys=["id"])),
      ("numeric coercion",lambda p:p["metric"].update(numeric=True)),
      ("fabricated pair",lambda p:p["details"].update(first_pair=[5,5])),
      ("unmatched evidence removed",lambda p:p["tables"][1]["lines"].pop()),
      ("result switched",lambda p:p.update(exact="9"))]:
        data=json.loads(raw);edit(data["calculations"][1]["parts"]["x1"]);save(ev,data)
        index=json.loads(checks);index["_vault/citations.json"]=sha(ev);save(sig,index)
        ok(label,verify().returncode==1)
        ev.write_bytes(raw);sig.write_bytes(checks)
    ok("restore relation",verify().returncode==0)

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:relational(Path(d))
    with tempfile.TemporaryDirectory() as d:verify_workbooks(Path(d))
    with tempfile.TemporaryDirectory() as d:check(Path(d))
    print(len(passed),"checks passed")
