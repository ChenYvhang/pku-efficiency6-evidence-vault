"""Synthetic rank and physical-position checks across 96 independent table permutations."""
from pathlib import Path
from collections import Counter
import csv,random,io,sys,tempfile
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kb import KB,save
def trial(folder,seed):
    rng=random.Random(seed)
    src=folder/"input";(src/"records").mkdir(parents=True)
    save(src/"case.json",dict(case_id=str(seed),material_root="records"))
    headers=["field","run","revision","state","notes","token"]
    rng.shuffle(headers)
    dates=seed%2
    def row(site,key,rev,flag,token):
        return dict(field=site,run=key,revision="2024-05-%02d"%rev if dates else str(rev),
                    state=flag,notes="stacked,\r\nreviewed" if rng.random()<.3 else "",token=token)
    records=[];winners=set();dropped=set();conflicts=set();older=set()
    for i in range(30):
        site="ab"[i%2];key=str(i//2)
        rev=rng.randint(10,23)
        for j in range(1,rng.randint(2,7)):
            s=f"low{i}v{j}";older.add(s)
            records.append(row(site,key,j,"good",s))
        top=f"last{i}"
        if i%5==0:
            records.append(row(site,key,rev,"good",top+"a"))
            records.append(row(site,key,rev,"void",top+"b"))
            conflicts.add(frozenset([top+"a",top+"b"]))
        elif i%3:
            winners.add(top);records.append(row(site,key,rev,"good",top))
        else:
            dropped.add(top);records.append(row(site,key,rev,"void",top))
    rng.shuffle(records)
    stream=io.StringIO(newline="")
    stream.write("# weather station\r\n"+"\r\n"*(seed%5))
    tab=seed%3==1
    out=csv.DictWriter(stream,fieldnames=headers,delimiter="\t" if tab else ",")
    head=len(stream.getvalue().splitlines())+1
    out.writeheader();starts={}
    for values in records:
        starts[values["token"]]=len(stream.getvalue().splitlines())+1
        out.writerow(values)
        if rng.random()<.1:stream.write("\r\n")
    path="records/master."+("tsv" if tab else "csv")
    (src/path).write_bytes(stream.getvalue().encode("utf-16" if seed%4==2 else "utf8"))
    v=KB(src,folder/"output",folder/"work")
    t=v.rows(path)
    result=t.latest(["field","run"],"revision",drop={"state":"void"})
    selected=lambda rows:{x["token"] for x in rows}
    assert selected(result.kept)==winners and selected(result.prior)==older
    assert selected(result.dropped)==dropped
    assert {frozenset(selected(group)) for group in result.conflicts}==conflicts
    assert Counter(r["token"] for r in t)==Counter(starts.keys())
    for r in t:
        parts=r.refs()
        assert parts[0]["line"]==head and parts[1]["line"]==r.n==starts[r["token"]]
        assert len(parts)==(3 if r["notes"] else 2)
    return len(t)
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        total=sum(trial(Path(d)/str(seed),seed) for seed in range(96))
    print("96 tables, 2880 composite keys,",total,"original row locations passed")
