"""Build research audit work orders with real source bytes. Neither scorer nor gold imports the Skill."""
from source import *
from fractions import Fraction as F
def rounded(z):
    f=F(z)
    return float((D(f.numerator)/f.denominator).quantize(D('0.000001'),rounding=ROUND_HALF_UP))
def mean(rows):return sum(rows,F())/len(rows)
def span(id,rs):return [(id,min(rs)),(id,max(rs))]
def attach(t,prefix):
    def ask(q,v,ms,refs):
        t.ask(prefix+str(len(t.items)+1),q+" 引 "+"/".join('M'+str(i) for i in ms)+"。",v,ms,refs,"answered" if v is not None else "insufficient")
    return ask
def bike(tag):
    year,minimum=("2011",18) if tag=="A" else ("2012",20)
    t=Ticket("bike",tag,year=int(year),minimum=minimum)
    with zipfile.ZipFile(RAW/"bike.zip") as z:
        hour=z.read("hour.csv");day=z.read("day.csv")
        desc=z.read("Readme.txt").decode().splitlines()
    t.medium("HR","old/usage.csv",hour);t.medium("DAY","latest/usage.csv",day)
    t.medium("DICT","source/dictionary.txt",("\n".join(desc[n-1] for n in [70,73,85])+"\n").encode())
    t.policy([
    "Capital Bikeshare 共享单车资料复核。只取 year 指定的 dteday 自然年。HR 是逐时档，DAY 是逐日档，按日期对齐。目录名不表示新旧版。instant 是各表内部序号。",
    "完整日要求 HR 的 hr 从 0 到 23 每小时恰有一行。核对 HR 各日 cnt 合计与 DAY 的 cnt。合计相等不能补造缺行，也不能认定缺小时的真实租车量为零。",
    "原计划直接用工作日全年的好天气小时，已由下一条替代，仅供解释差异。所有统计均保留实际行序。",
    "主样本先在全时段判定完整日，再取 DAY.workingday 为 1 的完整日，最后保留 HR.weathersit 为 1 或 2 的小时。仅纳入保留小时数不少于 minimum 的日期。不得改用 DAY 的天气。",
    "观察量是 HR.registered。主均值先求每个纳入日的入选小时均值，再按日期等权。对照均值按全部入选小时等权。差为主减对照。占比按入选 registered 之和除以 cnt 之和乘 100。",
    "敏感性只把 minimum 加一再算主均值，变化为敏感性减原主均值。所有运算最后一步四舍五入。峰值看主样本 registered 并列全部保留。"])
    h={i:r for i,r in table(hour) if r["dteday"][:4]==year};d={r["dteday"]:(i,r) for i,r in table(day) if r["dteday"][:4]==year}
    by=collections.defaultdict(list)
    for i,r in h.items():by[r["dteday"]].append(i)
    assert by.keys()==d.keys() and all(sum(int(h[i]["cnt"]) for i in ns)==int(d[k][1]["cnt"]) for k,ns in by.items())
    complete=[k for k,ns in by.items() if sorted(int(h[i]["hr"]) for i in ns)==list(range(24))]
    gap=[k for k in d if k not in complete];g=gap[0]
    pre={k:[i for i in by[k] if h[i]["weathersit"] in ("1","2")] for k in complete if d[k][1]["workingday"]=="1"}
    def sample(m):
        ds=[k for k,v in pre.items() if len(v)>=m]
        r=[i for k in ds for i in pre[k]]
        return ds,r,mean([mean([int(h[i]["registered"]) for i in pre[k]]) for k in ds])
    ds,r,mu=sample(minimum);ds1,r1,mu1=sample(minimum+1)
    agg=lambda col:sum(int(h[i][col]) for i in r)
    pooled=F(agg('registered'),len(r))
    hi=max(int(h[i]['registered']) for i in r);ties=[i for i in r if int(h[i]['registered'])==hi]
    ask=attach(t,"B")
    H=[("HR",1)];D0=[("DAY",1)];a=span("HR",r);b=span("DAY",[d[k][0] for k in ds])
    miss=span("HR",by[g])+[('DAY',d[g][0]),('DICT',1)]
    ask("年内逐时记录数？引 HR 表头及年内首末行",len(h),[1],H+span("HR",h))
    ask("完整日数？文字报告逐日总量核对结果。引两表表头和完整日对应 DAY 首末行及 DICT 小时定义",len(complete),[1,2],H+D0+span("DAY",[d[k][0] for k in complete])+[("DICT",1)])
    ask("不完整日数？引首个不完整日的 DAY 行、该日 HR 首末行和 DICT 小时定义",len(gap),[1,2],miss)
    ask("按修订方案入选的日期数？引 DAY 及 HR 入选首末行和 DICT 工作日定义",len(ds),[3,4],a+b+[("DICT",2)])
    ask("实际入选小时数？引 HR 表头、入选首末和 DAY 入选首末行",len(r),[4],H+a+b)
    for q,v in [("主均值",mu),("对照均值",pooled),("均值差",mu-pooled)]:
        ask(q+"？引 HR 表头与入选首末行",rounded(v),[4,5],H+a)
    ask("注册租车占比，按百分数？引 DICT 的总数定义、HR 表头和入选首末行",rounded(100*F(agg("registered"),agg("cnt"))),[4,5],a+H+[("DICT",3)])
    ask("提高门槛后的主均值变化？另列新样本日数，引 HR 表头及两套入选小时各自首末行",rounded(mu1-mu),[4,5,6],H+a+span("HR",r1))
    ask("注册峰值？列所有对应日期和小时，引全部峰值行及 HR 表头",hi,[4,6],H+[("HR",i) for i in ties])
    ask("年内首个不完整日最早一个缺行小时的真实总租车量？列日期、小时，引该日 DAY 行、HR 首末行及 DICT 小时定义",None,[1,2],miss)
    t.finish("城市出行论文复核。对照日档与小时档复算主分析，并量化权重和门槛的影响。",
    "各题均限工单 year。首末指指定子集实际来源文件物理行。计数和峰值用整数，均值、差和百分数用六位小数。明确哪版方法生效，缺证不得猜填。")
def field(tag):
    yr,minimum=(2007,16) if tag=="A" else (2008,18)
    t=Ticket("field",tag,start=yr,end=yr+1,minimum=minimum)
    raw=(RAW/"penguins_raw.csv").read_bytes()
    clean=(RAW/"penguins.csv").read_bytes()
    t.medium("FIELD","observations/penguins.csv",raw)
    t.medium("CUR","release/penguins.csv",clean)
    t.policy([
    "Palmer 企鹅两次野外季调查核对。按 FIELD 原表 Date Egg 前四位筛选 start 至 end，含两端。记录键是 studyName 与 Individual ID。跨年同号不能认作同一只。",
    "两表按原始物理行配对，使用前须逐行核对年份、物种首词、岛屿及体重，包括缺测标记。FIELD 保留原始信息，CUR 仅用于对账。不能按样本序号跨物种连接。",
    "完整性规则修订。仅保留 Clutch Completion 为 Yes、Sex 为 MALE 或 FEMALE、Body Mass (g)、Delta 15 N 与 Delta 13 C 均有数值的记录。NA 是未测。Comments 不参与过滤。",
    "基于完整性合格样本，按 Species 和 Sex 两列成组，将两年合并后应用 minimum 下限，等于下限保留。所有统计只取达标组，不能剔除整个物种或按年度分组。",
    "主均值先求每个达标组的平均体重，再让每组等权。对照按达标组全部个体等权。差值为主减对照。均值单位 kg，差值单位 g，先算完再舍入。",
    "敏感性只将下限加一，变化量为新主均值减原主均值，用 g。最重个体看原下限达标样本，全部并列保留。缺测的体重不能用其他记录推定。"])
    a=dict(table(raw));b=dict(table(clean));assert a.keys()==b.keys()
    for i,x in a.items():
        y=b[i]
        assert [x['Date Egg'][:4],x['Species'].split()[0],x['Island'],x['Body Mass (g)']]==[y['year'],y['species'],y['island'],y['body_mass_g']]
    ns=[i for i,r in a.items() if yr<=int(r['Date Egg'][:4])<=yr+1]
    keys=set((a[i]['studyName'],a[i]['Individual ID']) for i in ns)
    assert len(keys)==len(ns)
    by=collections.defaultdict(list)
    for i in ns:by[a[i]['Individual ID']].append(i)
    r0,r1=min((v[0],v[-1]) for v in by.values() if len(v)>1)
    mass="Body Mass (g)"
    eligible=[i for i in ns if a[i]["Clutch Completion"]=="Yes" and a[i]["Sex"] in ("MALE","FEMALE") and all(a[i][k]!="NA" for k in [mass,"Delta 15 N (o/oo)","Delta 13 C (o/oo)"])]
    groups=collections.defaultdict(list)
    for i in eligible:groups[a[i]['Species'],a[i]['Sex']].append(i)
    def sample(m):
        ok=[rs for rs in groups.values() if len(rs)>=m]
        out=sorted(i for rs in ok for i in rs)
        return len(ok),out,mean([mean([int(a[i][mass]) for i in rs]) for rs in ok])
    ng,rs,mu=sample(minimum);n2,alt,ms=sample(minimum+1)
    level=mean([int(a[i][mass]) for i in rs])
    hi=max(int(a[i][mass]) for i in rs)
    ties=[i for i in rs if int(a[i][mass])==hi]
    missing=next(i for i in ns if a[i][mass]=="NA")
    ask=attach(t,"F")
    h=[('FIELD',1)];c=[('CUR',1)]
    edges=lambda seq:span('FIELD',seq)
    both=lambda ids:[(k,i) for i in ids for k in ["FIELD","CUR"]]
    ids=[('FIELD',r0),('FIELD',r1)]
    ask("范围内原始记录数？说明对账结论，引两表表头及范围内各自首末行",len(ns),[1,2],h+c+edges(ns)+span("CUR",ns))
    ask("正确复合记录键有多少种？引 FIELD 表头和范围首末行",len(keys),[1],h+edges(ns))
    ask("如果只按 Individual ID 去重，记录数会少多少？列最早一组跨季重号及两次调查名，按该组首行最小选，引该组全部 FIELD 行及表头",len(keys)-len(by),[1],h+ids)
    ask("按完整性规则合格的记录数（尚未检查组大小）？引 FIELD 表头与这些记录首末行",len(eligible),[3],h+edges(eligible))
    for q,v in [("达标组数，列各组样本量含未达标组",ng),("达标样本量",len(rs))]:
        ask(q+"？引 FIELD 表头及达标样本首末行",v,[3,4],h+edges(rs))
    for q,v in [("主均值 kg",mu/1000),("对照均值 kg",level/1000),("两种均值差 g",mu-level)]:
        ask(q+"？引 FIELD 表头及达标样本首末行",rounded(v),[3,4,5],h+edges(rs))
    ask("敏感性变化 g？另列新的达标组数。引 FIELD 表头及前后达标样本各自首末行",rounded(ms-mu),[3,4,5,6],h+edges(rs)+edges(alt))
    ask("最重个体体重 g？列每个并列者的调查名与编号，引他们在两表的全部对应行",hi,[2,3,4,6],both(ties))
    ask("范围内首个体重缺测者的实测体重？列调查名与编号，引两表对应行",None,[1,2,6],both([missing]))
    t.finish("南极野外调查样本复审。核对整理版、个体键、分组入选和权重，追溯所有统计口径。",
    "首末按指定子集的 CSV 物理行。计数与实测原值用整数，均值、均值差与敏感性变化用六位小数。窗口、分组门槛以 case.json 为准。")
if __name__=="__main__":
    for tag in "AB":
        bike(tag);field(tag)
    (ROOT/"inputs.json").write_bytes(jd({k.name:digest(k.read_bytes()) for k in sorted(RAW.glob("*"))}))
