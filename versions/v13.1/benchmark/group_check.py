"""Compare the grouped evidence implementation with a separate integer/fraction reference.
Synthetic, deterministic. Run from the package root with python3 -B benchmark/group_check.py."""
import csv,io,random,json,sys
from pathlib import Path
from fractions import Fraction
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calctrace import get_group,compute

def rounded(x):
    # Half away from zero, using only integer operations on the fraction.
    a,b=abs(x.numerator)*100,x.denominator
    cents=(2*a+b)//(2*b)
    return Fraction((-1 if x<0 else 1)*cents,100)
def case(seed):
    rng=random.Random(seed)
    n=3+seed%17
    observed=[rng.randint(-3200,4100) for _ in range(n)]
    if seed%3==0:observed[0]=observed[1]=max(observed)
    if seed%3==1:observed[1]=observed[2]=min(observed)
    if seed%11==0:observed=[-1055]*n
    if seed%13==0:observed=[5]*n
    # Each integer represents a thousandth of the reported measurement unit.
    nominal={f"test{j}":v for j,v in enumerate(observed)}
    dec=lambda x:("-" if x<0 else "")+str(abs(x)//1000)+"."+str(abs(x)%1000).zfill(3)
    rows=[dict(key=k,site="N",flag="ok",measurement=dec(v),secondary="12.3",note="one\ntwo" if j==0 else "w,x") for j,(k,v) in enumerate(nominal.items())]
    rows+=[dict(key="excluded",site="N",flag="skip",measurement="99",secondary="33",note="suppressed"),
           dict(key="other",site="S",flag="ok",measurement="-90",secondary="-72",note="outside")]
    rng.shuffle(rows)
    fields=list(rows[0]);rng.shuffle(fields)
    sep=("\t",",",";","|")[seed%4]
    buf=io.StringIO(newline="")
    w=csv.DictWriter(buf,fieldnames=fields,delimiter=sep)
    buf.write("# sample\n\n")
    w.writeheader();w.writerows(rows)
    lines=buf.getvalue().splitlines()
    for op,integer in [("max",max(observed)),("min",min(observed)),("sum",sum(observed)),("mean",Fraction(sum(observed),n))]:
        expected=rounded(Fraction(integer,1000))
        raw,ns,meta=get_group(lines,dict(site="N",flag="ok"),"measurement",sep,op,"key")
        actual,_=compute("g",dict(g=raw),2)
        assert Fraction(str(actual))==expected,(seed,op,expected,actual)
        assert meta["count"]==n
        assert ns[0]==3 and ns==sorted(set(ns))
        assert not any(("excluded" in lines[i-1] or "other" in lines[i-1]) for i in ns)
        winners={k for k,v in nominal.items() if v==integer} if op in ("min","max") else set()
        assert set(meta["winners"])==winners
        cited="\n".join(lines[j-1] for j in ns)
        entries=list(csv.DictReader(io.StringIO(cited),delimiter=sep))
        assert {r["key"] for r in entries}==(winners or set(nominal))
if __name__=="__main__":
    for seed in range(96):case(seed)
    print("96 generated tables, 384 independently checked summaries passed")
