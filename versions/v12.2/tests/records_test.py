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
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:check(Path(d))
    print(len(passed),"checks passed")
