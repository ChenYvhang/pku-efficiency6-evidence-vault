"""Paired ablation of numeric proof binding, on synthetic layouts. No model or network.

For each layout, construct two correct answers and two wrong scalar values. The wrong number also
occurs in a cited source row. Pass the *identical* result to the regular citation checker and to that
checker with the trace of original field selection and calculation. Counts all warnings separately.
"""
from pathlib import Path
import sys,contextlib,io,itertools,json,tempfile,zipfile
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kb import KB,save

def test(root,layout,counts):
    enc,zipped,sep,flip=layout
    src=root/"in"
    src.mkdir(parents=True)
    file="gauge.tsv" if sep=="\t" else "gauge.csv"
    header=["复核_mm","初报_mm"]
    before,now=["12.5","17.5"],["17.5","12.5"]
    cols=lambda x: x[::-1] if flip else x
    raw=("\r\n".join(["# automated export",sep.join(["区","批次",*cols(header)]),
         sep.join(["东","B",*cols(now)]),sep.join(["西","A",*cols(before)]),
         sep.join(["东","A",*cols(before)])])+"\r\n").encode(enc)
    if zipped:
        with zipfile.ZipFile(src/"g.zip","w") as archive:archive.writestr(file,raw)
        file="g.zip!/"+file
    else:
        (src/file).write_bytes(raw)
    # One question per delivery: a warning on a different, correct question must not count as a detection.
    for index,(q,wrong) in enumerate(itertools.product(["N","D"],[False,True])):
        save(src/"case.json",dict(case_id="demo",questions=[dict(qid=q,question="东区 A 批复核值" if q=="N" else "东区 B 减 A 批复核差值")],
                                   output_contract={"result.json":{"case_id":"string","status":"string","answers":[]}}))
        make=lambda mode:KB(src,root/(str(index)+mode+"o"),root/(str(index)+mode+"w"))
        v=make("bound")
        a,b=[v.cell(file,dict(区="东",批次=x),"复核_mm") for x in ("A","B")]
        x=v.calc("a",a=a,unit="mm",label="东区 A") if q=="N" else v.calc("b-a",a=a,b=b,unit="mm",label="东区 B 减 A")
        assert x.value=={"N":12.5,"D":5}[q]
        answers=[dict(qid=q,value=17.5 if wrong else x.value,status="answered",claims=[x.claim])]
        R=dict(case_id="demo",status="completed",answers=answers)
        payload=json.dumps(R,ensure_ascii=False)
        for mode,obj in [("unbound",make("plain")),("bound",v)]:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    report=obj.finish(json.loads(payload))
                outcome="warn" if report["citation_warnings"] else "pass"
            except ValueError as e:
                if "复算结果" not in str(e): raise
                outcome="stop"
            counts[mode]["wrong" if wrong else "valid"][outcome]+=1

def main():
    counts={k:{group:dict(warn=0,stop=0,**{"pass":0}) for group in ("valid","wrong")} for k in ("unbound","bound")}
    with tempfile.TemporaryDirectory() as tmp:
        for n,layout in enumerate(itertools.product(["utf8","utf-16","gbk"],[False,True],[",","\t"],[False,True])):
            test(Path(tmp)/str(n),layout,counts)
    print(json.dumps(counts,ensure_ascii=False,indent=1))
    assert counts["bound"]["wrong"]["stop"]==48 and counts["bound"]["valid"]["pass"]==48
    print("paired numeric check: OK")
if __name__=="__main__":main()
