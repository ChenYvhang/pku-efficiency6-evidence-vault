"""Offline numeric grounding tests. Covers CSV line ranges, unit input, provenance and independent verification."""
import contextlib,io,json,hashlib,subprocess,sys,tempfile,zipfile,copy
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kb import KB,save,sha
from calctrace import compute
passed=[]
def check(name,x):
    assert x,name
    passed.append(name)
def reject(name,func,match):
    try: func()
    except ValueError as err:
        check(name,match in str(err))
    else: raise AssertionError(name)

def exercise(root):
    src,out,work=root/"input",root/"output",root/"work"
    (src/"data").mkdir(parents=True)
    sheet='# 注释\r\n\r\n编号,观测,位移_mm,旁通_mm,状态,备注\r\nS1,1,2.5,2,通过,"日志\r\n补录"\r\nS1,2,14,5,撤回,作废\r\nS1,2,5.0,14,通过,复核\r\nS2,2,,9,通过,空值\r\n'
    p="data/表.csv"
    (src/p).write_bytes(sheet.encode('gbk'))
    t="data/说明.md"
    (src/t).write_bytes("基线 1.025 m\n旧基线 11.025 m\n".encode('utf-16'))
    (src/"data/说明旧.md").write_bytes(b"old notes\n")
    (src/"data/映射.tsv").write_text("编号\t代号\nS1\tAA\n",encoding="utf8")
    with zipfile.ZipFile(src/"data/data.zip","w") as z:z.writestr("附加.csv",sheet.encode("gbk"))
    save(src/"case.json",dict(case_id="disp",material_root="data",questions=[dict(qid="Q",question="最终距离")],
        output_contract={"result.json":dict(case_id="id",status="completed",answers=[])}))
    v=KB(src,out,work)
    def register(d,p):
        return dict(key=d,checksum=sha(src/p),name=p.split("/")[-1])
    ledger=[register("M",p),register("N",t),register("F","data/映射.tsv"),dict(key="V",checksum="b"*64,name="说明旧.md")]
    status={r["key"]:"current" for r in ledger}
    kw=dict(id_key="key",hash_key="checksum",name_key="name")
    reject("ambiguous alias",lambda:v.catalog(ledger,status,**kw,aliases=[("a","M"),("a","F")]),"多个目标")
    reject("duplicate id",lambda:v.catalog(ledger+[ledger[0]],status,**kw),"重复")
    reject("unknown status",lambda:v.catalog(ledger,{},**kw),"状态")
    c=v.catalog(ledger,status,**kw,aliases={"x":"xx","xx":"all","rr":"rr","lost":"z"},endpoints={"all":"M"})
    check("content copies and absent",len(c.paths["M"])==2 and not c.paths["V"])
    check("alias chains",c.resolved=={"xx":"M","x":"M"} and c.issues=={"rr":"cycle","lost":"dangling"})
    check("index and conflicts", c.index[0]["aliases"]==["x","xx"] and c.conflicts==["data/说明旧.md"])
    select={"编号":"S1","观测":2,"状态":"通过"}
    x=v.cell(p,select,"位移_mm")
    check("source line includes wrapped predecessor",x.raw=="5.0" and [a["line"] for a in x.citations]==[3,7])
    wrapped=v.cell("data/data.zip!/附加.csv",dict(编号="S1",观测="1"),"位移_mm")
    check("wrapped archive row",wrapped.raw=="2.5" and [a["line"] for a in wrapped.citations]==[3,4,5])
    check("TSV string",v.cell("data/映射.tsv",{"编号":"S1"},"代号").raw=="AA")
    reject("no match",lambda:v.cell(p,dict(编号="S3"),"位移_mm"),"匹配 0")
    reject("two rows",lambda:v.cell(p,dict(编号="S1",观测=2),"位移_mm"),"匹配 2")
    reject("wrong column",lambda:v.cell(p,select,"位移_cm"),"列名")
    reject("empty",lambda:v.cell(p,dict(编号="S2"),"位移_mm"),"为空")
    reject("non-number",lambda:v.calc("y",y=v.cell(p,select,"状态")),"十进制")
    reject("substring",lambda:v.number(v.cite(t,line=2),"1.025"),"唯一")
    b=v.number(v.cite(t,line=1),"1.025")
    reject("missing variable",lambda:v.calc("d+z",d=x),"缺少")
    reject("unused variable",lambda:v.calc("b",b=b,d=x),"未使用")
    reject("no execution",lambda:v.calc("abs(d)", d=x),"只允许")
    reject("no exponentiation",lambda:v.calc("d**2",d=x),"只允许")
    reject("zero division",lambda:v.calc("d/(d-d)",d=x),"分母")
    check("decimal arithmetic",compute("a+b",dict(a="0.1",b="0.2"))[0]==0.3)
    check("explicit rounding",compute("a/2",dict(a="1.25"),2)[0]==0.63)
    check("negative inputs",compute("(a-b)*10",dict(a="-4",b="−3"))[0]==-10)
    reject("no silent rounding",lambda:compute("v/3",dict(v="1")),"places")
    answer=v.calc("b+(d-e)/1000",b=b,d=x,e=wrapped,places=4,unit="m",label="距离")
    check("computed output",answer.value==1.0275 and "1.0275 m" in answer.claim["text"])
    result=dict(case_id="disp",status="completed",answers=[dict(qid="Q",status="answered",value=answer.value,claims=[answer.claim])])
    wrong=copy.deepcopy(result)
    wrong["answers"][0]["value"]=14
    reject("plausible adjacent value",lambda:v.finish(wrong),"复算结果")
    with contextlib.redirect_stdout(io.StringIO()):
        info=v.finish(result)
    check("no false warning on derived answer",info["citation_warnings"]==0)
    pack=out/"_vault"
    check("no schema changes",json.loads((out/"result.json").read_text(encoding="utf8"))==result)
    check("formula trace",len(json.loads((pack/"citations.json").read_text(encoding="utf8"))["calculations"])==1)
    def verify():
        return subprocess.run([sys.executable,"-I","-X","utf8","-B",str(pack/"verify.py"),"--input",str(src)],text=True,encoding="utf8",capture_output=True)
    proc=verify()
    check("offline recheck "+proc.stderr,proc.returncode==0 and "recomputed 1" in proc.stdout)
    # Rehash changed copies to test arithmetic independently of regular file-integrity checks.
    for label,name,edit,word in [
        ("value", "result.json", lambda x:x["answers"][0].update(value=14),"复算结果"),
        ("equation","_vault/citations.json",lambda x:x["calculations"][0].update(expr="b+(d+e)/1000"),"算式"),
        ("selector","_vault/citations.json",lambda x:x["calculations"][0]["parts"]["d"]["selector"].pop("状态"),"匹配 2"),
        ("column","_vault/citations.json",lambda x:x["calculations"][0]["parts"]["d"].update(column="旁通_mm"),"原始数值变动"),
        ("claim reference","result.json",lambda x:x["answers"][0]["claims"][0]["citations"].pop(),"未绑定")]:
        path=out/name
        raw=path.read_bytes()
        obj=json.loads(raw)
        edit(obj)
        save(path,obj)
        sums=pack/"checksums.json"
        original=sums.read_bytes()
        changed=json.loads(original)
        changed[name]=sha(path)
        save(sums,changed)
        proc=verify()
        check(label+" "+proc.stdout+proc.stderr,proc.returncode==1 and word in proc.stdout)
        path.write_bytes(raw)
        sums.write_bytes(original)
    check("original delivery intact",verify().returncode==0)

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:exercise(Path(tmp))
    print(len(passed),"checks passed")
