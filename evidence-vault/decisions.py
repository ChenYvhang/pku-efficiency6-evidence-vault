"""A scoped, two-date resolver. Interpret prose first; dates and ranks are never inferred from filenames."""
from datetime import date
from itertools import product
from typing import NamedTuple
import re
class Decision(NamedTuple):
    ids:list
    status:str
    missing:object
    relevant:list
    text:str
    claim:object=None

def _valid(x,msg):
    if not x:raise ValueError(msg)
def _day(x):
    _valid(isinstance(x,str) and re.fullmatch(r"\d{4}-\d\d-\d\d",x),"日期须为 YYYY-MM-DD")
    return date.fromisoformat(x)
def _normalize(rules):
    index={}
    keys={"id","issued","start","end","rank","when","void","enabled","missing","refs"}
    for r in rules:
        _valid(isinstance(r,dict) and not set(r)-keys,f"不认识的规则字段，允许 {sorted(keys)}")
        name=r.get("id")
        _valid(isinstance(name,str) and name.strip()==name and name and name not in index,"编号重复、空或带首尾空白")
        published=_day(r["issued"])
        start=_day(r["start"])
        end=_day(r["end"]) if r.get("end") not in ("",None) else date.max
        _valid(start<end,"终止日须晚于起日")
        rank=r.get("rank",0)
        _valid(type(rank)==int or isinstance(rank,str) and re.fullmatch(r"-?\d{1,9}",rank),"优先级须为整数")
        enabled=r.get("enabled",True)
        _valid(type(enabled) is bool,"enabled 需要布尔值，先按材料解释签发状态")
        when=r.get("when",{})
        _valid(isinstance(when,dict) and all(isinstance(k,str) and k.strip() and type(v) in (str,int)
            and str(v).strip() for k,v in when.items()),"条件空缺不能当通配，确实不限时填 *")
        _valid(r.get("missing") is None or isinstance(r["missing"],str),"missing 填缺证说明")
        void=r.get("void") or ""
        _valid(isinstance(void,str) and void==void.strip() and void!=name,"撤回目标无效")
        index[name]=(published,start,end,int(rank),enabled,
            {k:str(v).strip() for k,v in when.items() if str(v).strip()!="*"},void,(r.get("missing") or "").strip())
    for key,row in index.items():
        _valid(not row[6] or row[6] in index,f"{key} 撤回目标未声明，请核对相关版本是否齐全")
    return index

def decide(rules,facts,*,on,known,domains=None):
    """Return winning ids or a precise gap. Explicit priorities only. No lower-ranked fallback on missing evidence."""
    table=_normalize(rules)
    day,cut=_day(on),_day(known)
    _valid(isinstance(facts,dict) and all(isinstance(k,str) and (v is None or type(v) in (str,int)) for k,v in facts.items()),
           "facts 请用条件字典，未知值填空串或 None")
    observed={k:str(v).strip() for k,v in facts.items() if v is not None and str(v).strip()}
    _valid("*" not in observed.values(),"观测条件不能用通配符，未知填 None")
    domains={} if domains is None else domains
    _valid(isinstance(domains,dict),"domains 请用字典")
    choices={}
    for k,opts in domains.items():
        _valid(isinstance(k,str) and isinstance(opts,(tuple,list)) and opts and
               all(type(x) in (int,str) and str(x).strip() not in ("","*") for x in opts),"枚举域须为非空候选列表")
        choices[k]=sorted(set(str(x).strip() for x in opts))
        _valid(k not in observed or observed[k] in choices[k],f"{k} 不在声明的枚举范围内")
    pool={k:v for k,v in table.items() if v[4] and v[0]<=cut and v[1]<=day<v[2]
          and all(observed.get(f,x)==x for f,x in v[5].items())}
    unknown=sorted({f for row in pool.values() for f in row[5] if f not in observed})
    axes=[];size=1
    for f in unknown:
        values=sorted({row[5][f] for row in pool.values() if f in row[5]})
        axis=choices.get(f,values+[None])
        size*=len(axis);axes.append(axis)
    _valid(size<=4096 and size*len(pool)<=200000,"缺失条件组合过多，请补齐条件或分条款核对")
    outcomes={};witness=set()
    for combo in product(*axes):
        subject={**observed,**dict(zip(unknown,combo))}
        active={k for k,v in pool.items() if all(subject[f]==x for f,x in v[5].items())}
        # Process every source of revocation before its target. A cancelled cancellation has no effect.
        incoming={k:0 for k in active}
        for k in active:
            target=pool[k][6]
            if target in active:incoming[target]+=1
        queue=[k for k in active if not incoming[k]]
        disabled=set()
        for k in queue:
            target=pool[k][6]
            if target not in active:continue
            if k not in disabled:disabled.add(target)
            incoming[target]-=1
            if not incoming[target]:queue.append(target)
        _valid(len(queue)==len(active),"同范围内存在循环撤回，需人工裁定")
        eligible=[k for k in active-disabled if not pool[k][6]]
        rank=max((pool[k][3] for k in eligible),default=None)
        winners=tuple(sorted(k for k in eligible if pool[k][3]==rank))
        outcomes[combo]=winners
        witness.update(winners)
        for k in active:
            if pool[k][6] in active:witness.update((k,pool[k][6]))
    answers=sorted(set(outcomes.values()))
    ids=list(answers[0]) if len(answers)==1 else []
    why=None;state="answered"
    if len(answers)>1:
        affects=[]
        for j,f in enumerate(unknown):
            bins={}
            for combo,win in outcomes.items():bins.setdefault(combo[:j]+combo[j+1:],set()).add(win)
            if any(len(s)>1 for s in bins.values()):affects.append(f)
        variants=["+".join(s) or "无" for s in answers]
        state="insufficient"
        why="待确认 "+"/".join(affects)+"，可能适用 "+" 或 ".join(variants[:8])+(" 等" if len(variants)>8 else "")
    elif not ids:state="insufficient";why="该时点与范围没有生效且未被撤回的条款"
    elif len(ids)>1:
        state="conflict";why="并列最高优先级，需裁定 "+"、".join(ids)
    elif table[ids[0]][7]:
        state="insufficient";why=table[ids[0]][7]+"，不自动降级"
    scope="，".join(k+"="+observed.get(k,"未知") for k in sorted({f for r in table.values() for f in r[5]}))
    text=f"适用日 {on}，截至 {known} 已公布，"+(scope+"。" if scope else "")
    edges=[k+"→"+table[k][6] for k in sorted(witness) if table[k][6]]
    if edges:text+="涉及的撤回关系 "+"、".join(edges)+"。"
    text+="最高级 "+"、".join(ids)+"。" if ids else ""
    if unknown and len(answers)==1:text+="未知条件各分支结论相同。"
    if why:text+=why+"。"
    return Decision(ids,state,why,sorted(witness),text)

def decision_record(spec):
    d=decide(**spec)
    return {k:v for k,v in d._asdict().items() if k!="claim"}

def check_decision(t,result):
    data=decision_record(t["spec"])
    _valid(data==t["decision"],"版本决策与重放不一致")
    a=result[t["key"]][t["index"]]
    c=a["claims"][t["claim_index"]]
    _valid(c=={"text":data["text"],"citations":t["citations"]},"适用条件或版本依据变化")
    if t["has_rules"]:_valid(sorted(a["rules"])==data["ids"],"所填版本与决策不符")
    state=data["status"]
    if state!="answered":
        _valid(a.get("value") is None and a.get("status")==state and str(a.get("missing") or "").strip(),
               "版本未决，须保留对应状态并说明缺口，不可填值")
