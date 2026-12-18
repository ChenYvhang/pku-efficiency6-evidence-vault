"""Independently recompute gold and exact reference coordinates with SQLite and decimal arithmetic."""
from pathlib import Path
import json,io,csv,hashlib,zipfile,sqlite3
from decimal import Decimal as D,ROUND_HALF_UP
root=Path(__file__).resolve().parent
def check(folder):
    g=json.loads((folder/"gold.json").read_bytes())
    c=json.loads((folder/"input/case.json").read_bytes())
    assert c['case_id']==g['case_id']
    db=sqlite3.connect(":memory:");sql=db.execute
    names={};tables={}
    reg={r["id"]:r["sha256"] for r in csv.DictReader((folder/"input/rules/register.csv").read_text().splitlines())}
    with zipfile.ZipFile(folder/"input/lab/sources.zip") as z:
        for path,meta in g["docs"].items():
            k=meta["id"]
            data=z.read(path.split("!/")[1]) if k else (folder/"input"/path).read_bytes()
            assert hashlib.sha256(data).hexdigest()==meta["sha"]
            assert meta["text"]=={str(i):s for i,s in enumerate(data.decode().splitlines(),1)}
            if k:
                assert reg[k]==meta["sha"];names[k]=path
                if path.endswith(".csv"):
                    rows=list(csv.reader(io.StringIO(data.decode())))
                    assert len(rows)==len(meta["text"])
                    tables[k]=[(n,*row) for n,row in enumerate(rows[1:],2)]
    def put(i,value,ms,coords):
        e=g["items"][i-1]
        if type(value)==D:value=float(value.quantize(D(".000001"),rounding=ROUND_HALF_UP))
        assert e["value"]==value and e["status"]==("answered" if value is not None else "insufficient"),(e["id"],e["value"],value)
        assert set(map(tuple,e['anchors']))=={(names[id],str(n)) for id,n in coords}|{('rules/method.md',str(m)) for m in ms},e["id"]
    def count(view):return sql("select count(*) from "+view).fetchone()[0]
    def edge(k,view,f='n'):return [(k,x) for x in sql(f"select min({f}),max({f}) from {view}").fetchone()]
    def avg(view,key,x):
        pairs=list(sql(f"select sum({x}),count(*) from {view} group by {key}"))
        return sum(D(a)/b for a,b in pairs)/len(pairs),D(sum(a for a,b in pairs))/sum(b for a,b in pairs)
    if "HR" in names:
        sql("create table day(n int,d text primary key,w int,c int)")
        sql("create table hr(n int,d text,h int,w int,x int,c int,unique(d,h))")
        db.executemany("insert into day values(?,?,?,?)",[(r[0],r[2],r[8],r[16]) for r in tables['DAY'] if int(r[2][:4])==c["year"]])
        db.executemany("insert into hr values(?,?,?,?,?,?)",[(r[0],r[2],r[6],r[10],r[16],r[17]) for r in tables['HR'] if int(r[2][:4])==c["year"]])
        sql("create view full_days as select d from hr group by d having count(*)=24 and min(h)=0 and max(h)=23")
        assert not sql("select day.d from day left join hr using(d) group by day.d having sum(hr.c) is not day.c").fetchall()
        sql("create view good as select hr.*,day.n j,count(*) over(partition by d) size from hr join full_days using(d) join day using(d) where day.w and hr.w in(1,2)")
        sql("create view s as select * from good where size>="+str(c['minimum']))
        sql("create view t as select * from good where size>"+str(c['minimum']))
        sql("create view gaps as select * from day where d not in(select d from full_days)")
        day,n=sql("select d,n from gaps order by n limit 1").fetchone()
        missing=[("DAY",n),("DICT",1)]+[("HR",x) for x in sql("select min(n),max(n) from hr where d=?",(day,)).fetchone()]
        h=[("HR",1)];s=edge("HR","s")
        put(1,count("hr"),[1],h+edge("HR","hr"))
        put(2,count("full_days"),[1,2],h+[("DAY",1),("DICT",1)]+edge("DAY","day join full_days using(d)"))
        put(3,count("gaps"),[1,2],missing)
        put(4,count("(select distinct d from s)"),[3,4],s+edge("DAY","s","j")+[("DICT",2)])
        put(5,count("s"),[4],s+h+edge("DAY","s","j"))
        a,b=avg("s","d","x")
        for j,v in enumerate((a,b,a-b),6):put(j,v,[4,5],s+h)
        x,y=sql("select sum(x),sum(c) from s").fetchone()
        put(9,100*D(x)/y,[4,5],s+h+[("DICT",3)])
        put(10,avg("t","d","x")[0]-a,[4,5,6],s+h+edge("HR","t"))
        peak=sql("select max(x) from s").fetchone()[0]
        put(11,peak,[4,6],h+[("HR",i) for i, in sql("select n from s where x=?",(peak,))])
        put(12,None,[1,2],missing)
    else:
        sql("create table f(n int,k text,id text,sp text,s text,x int,eligible int,unique(k,id))")
        for r,u in zip(tables["FIELD"],tables["CUR"]):
            assert (r[0],r[3].split()[0],r[5],r[9][:4],r[13])==(u[0],u[1],u[2],u[8],u[6])
            if c["start"]<=int(u[8])<=c["end"]:
                sql("insert into f values(?,?,?,?,?,?,?)",(r[0],r[1],r[7],r[3],r[14],None if r[13]=="NA" else r[13],
                    r[8]=="Yes" and r[14] in ("FEMALE","MALE") and all(x!="NA" for x in (r[13],r[15],r[16]))))
        sql("create view good as select *,count(*) over(partition by sp,s) size from f where eligible")
        sql("create view a as select * from good where size>="+str(c['minimum']))
        sql("create view b as select * from good where size>"+str(c['minimum']))
        h=[("FIELD",1)];e=edge("FIELD","f");span=edge("FIELD","a")
        put(1,count("f"),[1,2],h+[("CUR",1)]+e+edge("CUR","f"))
        put(2,count("(select distinct k,id from f)"),[1],h+e)
        repeated=sql("select id from f group by id having count(*)>1 order by min(n) limit 1").fetchone()[0]
        put(3,count("f")-count("(select distinct id from f)"),[1],h+[("FIELD",n) for n, in sql("select n from f where id=?",(repeated,))])
        put(4,count("good"),[3],h+edge("FIELD","good"))
        put(5,count("(select distinct sp,s from a)"),[3,4],h+span)
        put(6,count("a"),[3,4],h+span)
        a,b=avg("a","sp,s","x")
        for j,v in enumerate((a/1000,b/1000,a-b),7):put(j,v,[3,4,5],h+span)
        put(10,avg("b","sp,s","x")[0]-a,[3,4,5,6],h+span+edge("FIELD","b"))
        peak=sql("select max(x) from a").fetchone()[0]
        put(11,peak,[2,3,4,6],[(k,n) for n, in sql("select n from a where x=?",(peak,)) for k in names])
        put(12,None,[1,2,6],[(k,sql("select min(n) from f where x is null").fetchone()[0]) for k in names])
    db.close()
    return len(g["items"])
if __name__=="__main__":
    assert __debug__
    print(sum(check(f) for f in sorted((root/"cases").glob("*/*"))),"values and evidence sets checked")
