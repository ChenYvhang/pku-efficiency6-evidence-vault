"""New local replication requests. Use immutable real measurements, never create or impute data."""
from pathlib import Path
import hashlib,zipfile,csv,io,json,statistics,collections
from decimal import Decimal as D,localcontext,ROUND_HALF_UP
from datetime import datetime,timedelta
ROOT=Path(__file__).resolve().parent
RAW=ROOT/"raw"
def digest(b):return hashlib.sha256(b).hexdigest()
def jd(x):return (json.dumps(x,ensure_ascii=False,indent=1)+"\n").encode()
def r(x,n=4):return float(D(x).quantize(D(1).scaleb(-n),rounding=ROUND_HALF_UP))
def pack(files):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for k,v in files.items():
            i=zipfile.ZipInfo(k,(2026,12,17,0,0,0));i.create_system=3
            z.writestr(i,v,compress_type=zipfile.ZIP_DEFLATED)
    return b.getvalue()
def split(buf):return buf.decode("utf8").splitlines()
def table(buf):
    return [(i,rec) for i,rec in enumerate(csv.DictReader(io.StringIO(buf.decode("utf8"))),2)]
def avg(xs):return sum(xs,D(0))/len(xs)
def edges(key,rows):return [(key,1),(key,min(i for i,_ in rows)),(key,max(i for i,_ in rows))]
class Ticket:
    def __init__(self,name,tag,**params):
        self.id=name+"-"+tag
        self.root=ROOT/"cases"/name/tag
        self.archive={};self.docs={};self.reg={};self.files={};self.questions=[];self.items=[];self.paths={};self.params=params
    def medium(self,key,member,body,values=None):
        p="lab/sources.zip!/"+member
        self.paths[key]=p;self.reg[key]=digest(body);self.archive[member]=body
        self.docs[p]=dict(id=key,sha=digest(body),text=values if values is not None else {str(i):s for i,s in enumerate(split(body),1)})
    def policy(self,lines):
        p="rules/method.md"
        b=("\n".join(lines)+"\n").encode()
        self.docs[p]=dict(id=None,sha=digest(b),text={str(i):s for i,s in enumerate(lines,1)})
        self.paths["method"]=p;self.files[p]=b
    def ask(self,key,q,val,method,refs,status="answered"):
        self.questions.append(dict(id=key,question=q))
        anchors=[]
        for ref,n in [*(("method",x) for x in method),*refs]:
            entry=[self.paths[ref],str(n)]
            assert self.docs[entry[0]]["text"][entry[1]].strip()
            if entry not in anchors:anchors.append(entry)
        self.items.append(dict(id=key,status=status,value=val,anchors=anchors))
    def finish(self,title,notes):
        self.files["lab/sources.zip"]=pack(self.archive)
        p="rules/register.csv";b=("id,sha256\n"+"".join(f"{k},{v}\n" for k,v in self.reg.items())).encode()
        self.files[p]=b
        self.docs[p]=dict(id=None,sha=digest(b),text={str(i):s for i,s in enumerate(split(b),1)})
        self.files["case.json"]=jd(dict(case_id=self.id,material_root="lab",admin_files=[p,"rules/method.md"],**self.params,
          questions=self.questions,output_contract={"result.json":{"case_id":"照抄","status":"有未决则partial，否则completed",
          "answers":"数组 {id,status(answered/insufficient/conflict),value(数值题用数字，未决null),claims:[{text,citations:[{path,line或cell,quote,sha256,doc_id}]}],missing(未决说明或null)}"}}))
        self.files["task.md"]=(title+"\n"+notes+"""
每题列依据和计算口径。M 后数字指 method.md 对应物理行，题中指定的 M 行和原件位置都须引用。用 /input 相对路径，压缩成员写 包.zip!/成员，按 register.csv 核对其原始字节，sha256 小写，doc_id 用登记号，管理文件为 null。文本 line 从 1 起含空行，quote 用本行非空连续原文。未决说明缺口。不得联网。交付 result.json，复核附件可留。保留 /app/work/run.py，同结构新输入可原样重跑，所问范围和行号可变。""").encode()
        for name,b in self.files.items():
            f=self.root/"input"/name
            f.parent.mkdir(exist_ok=True,parents=True);f.write_bytes(b)
        assert len({q['id'] for q in self.items})==len(self.items)
        (self.root/"gold.json").write_bytes(jd(dict(case_id=self.id,docs=self.docs,items=self.items)))

