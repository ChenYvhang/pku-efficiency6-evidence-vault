"""Independent synthetic checks. The oracle uses recursive veto and Decimal prefix exponents."""
from pathlib import Path
from itertools import product
from decimal import Decimal as D, ROUND_HALF_UP,localcontext
import random,sys
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from decisions import decide
from metrology import measured

def oracle(rules,known,on,site,kind):
    visible={r["id"]:r for r in rules if r["enabled"] and r["issued"]<=known
             and r["start"]<=on<r["end"] and r["when"]["site"] in ("*",site) and r["when"]["kind"] in ("*",kind)}
    def live(name):
        return not any(live(n) for n,r in visible.items() if r["void"]==name)
    options=[(v["rank"],k) for k,v in visible.items() if not v["void"] and live(k)]
    return tuple(sorted(k for priority,k in options if priority==max(options)[0]))
def policy(rng):
    def day(i):return f"2025-03-{i:02d}"
    count=0
    for j in range(160):
        entries=[]
        for n in range(14):
            entries.append(dict(id=str(n),issued=day(rng.randint(1,18)),start=day(rng.randint(1,13)),
                                end=day(rng.randint(14,29)),rank=rng.randrange(3),enabled=rng.random()>.1,
                                when={"site":rng.choice("*AB"),"kind":rng.choice("*PQ")},
                                void=str(rng.randrange(n)) if n and rng.random()<.34 else ""))
        rng.shuffle(entries)
        known,on=day(rng.randint(8,25)),day(rng.randint(5,25))
        for s,t in product(("A","B",None),("P","Q",None)):
            outcomes={oracle(entries,known,on,x,y) for x,y in product(s or "AB",t or "PQ")}
            expected=list(next(iter(outcomes))) if len(outcomes)==1 else []
            result=decide(entries,{"site":s,"kind":t},on=on,known=known,domains={"site":["A","B"],"kind":["P","Q"]})
            status="insufficient" if not expected else "answered" if len(expected)==1 else "conflict"
            if result.ids!=expected or result.status!=status:raise AssertionError((j,s,t,result,expected))
            count+=1
    return count
def physical(rng):
    count=blocked=0
    with localcontext() as ctx:
        ctx.prec=70
        for (p,e),(q,f),(t,d),(s,k),u in product([("nW",-9),("μW",-6),("mW",-3),("W",0)],
                [("uW",-6),("mW",-3),("W",0)],[("ms",".001"),("s","1"),("min","60"),("h","3600")],
                [("mm²",-6),("cm2",-4),("m^2",0)],["1","%"]):
            x,y,z,a,b=(D(rng.randint(1,500)) for _ in range(5))
            # Compare decimal scaling in SI against the engine's rational arithmetic.
            answer=((x.scaleb(e)-y.scaleb(f))*z*D(d)*b/(a.scaleb(k)*(100 if u=="%" else 1)))
            answer=answer.scaleb(-3).quantize(D("0.000001"),rounding=ROUND_HALF_UP)
            terms={n:dict(raw=str(v),quantity=sym) for n,v,sym in zip("xyztb",(x,y,z,a,b),(p,q,t,s,u))}
            representable=answer==answer.to_integral_value() or D(str(float(answer)))==answer
            try:got,printed=measured("(x-y)*z*b/t",terms,"kJ/m²",6)
            except ValueError as exc:
                if representable or "JSON" not in str(exc):raise
                blocked+=1
                continue
            if D(str(got))!=answer or D(printed)!=answer:raise AssertionError((terms,answer,got))
            count+=1
    return f"{count} mixed-unit values plus {blocked} JSON precision refusals"
if __name__=="__main__":
    rng=random.Random(290131)
    print(policy(rng),"scope checks and",physical(rng),"passed")
