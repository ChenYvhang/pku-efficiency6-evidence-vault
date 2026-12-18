"""Paired check of window membership and weighting against a separate integer ground truth."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from fractions import Fraction
import random,io,sys,csv,json
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calctrace import get_group,compute

def rounded(x):
    a,b=abs(x.numerator)*100,x.denominator
    y=(2*a+b)//(2*b)
    return Fraction((-1 if x<0 else 1)*y,100)

def case(seed):
    rng=random.Random(seed)
    start=datetime(2024,2,29,23,30,tzinfo=timezone.utc)
    window=("stamp",start.isoformat(),(start+timedelta(hours=1)).isoformat())
    span=[-1,0,1,160,1200,2400,3200,3599,3600,3601]
    rows=[]
    vals=[]
    for i,seconds in enumerate(span):
        at=start+timedelta(seconds=seconds)
        offset=rng.choice([-720,-420,-210,0,60,330,345,480,540,840])
        stamp=at.astimezone(timezone(timedelta(minutes=offset))).isoformat().replace("+00:00","Z")
        y=rng.randrange(-1500,1500)
        w=rng.randrange(1,51)
        primary=i!=5; good=i!=4
        if seconds in [0,3599] and seed%2==0:y=1600
        if not (0<=seconds<3600 and good and primary):y=3000
        else:vals.append((f"id-{i}",y,w))
        rows.append(dict(id=f"id-{i}",stamp=stamp,reading=y,seconds=w,mirror="x" if primary else "z",
                         flag="ok" if good else "bad",note="a\nb" if i==3 else "a,b"))
    rng.shuffle(rows)
    names=list(rows[0]);rng.shuffle(names)
    sep=("\t",",",";","|")[seed%4]
    buf=io.StringIO(newline="")
    buf.write("# export\n"+"\n"*(seed%3))
    writer=csv.DictWriter(buf,names,delimiter=sep)
    writer.writeheader();writer.writerows(rows)
    lines=buf.getvalue().splitlines()
    tests=dict(max=max(x[1] for x in vals),min=min(x[1] for x in vals),
        wmean=Fraction(sum(x*w for _,x,w in vals),sum(w for _,x,w in vals)))
    for op,ref in tests.items():
        raw,ns,scope=get_group(lines,dict(mirror="x",flag="ok"),"reading",sep,op,"id","seconds" if op=="wmean" else None,window)
        result,_=compute("r",dict(r=raw),2)
        assert Fraction(str(result))==rounded(Fraction(ref))
        ids={a for a,y,w in vals if op=="wmean" or y==ref}
        if op=="wmean":
            assert int(scope["weight_sum"])==sum(w for _,_,w in vals)
            assert int(scope["weighted_sum"])==sum(y*w for _,y,w in vals)
        else:assert set(scope["winners"])==ids
        assert scope["count"]==len(vals)
        physical=io.StringIO("\n".join(lines[n-1] for n in ns))
        assert {r["id"] for r in csv.DictReader(physical,delimiter=sep)}==ids
    return len(vals)
if __name__=="__main__":
    results=[case(i) for i in range(128)]
    print(f"{len(results)} time-window tables, {3*len(results)} independent numerical and citation checks passed")
